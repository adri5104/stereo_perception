"""GPU wrapper around a Depth Anything V2 *metric* depth model (Hugging Face transformers)."""

import time

import numpy as np
import torch
import torch.nn.functional as F

from monocular_depth.depth_utils import model_input_size

# ImageNet statistics used by the Depth Anything preprocessor
_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)


class DepthEstimator:
    """Predicts metric depth (meters) for a bgr8 image.

    Preprocessing is done on the GPU (no PIL, one host->device upload and one device->host
    download per frame). Metric checkpoints output meters directly:
      * ``depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf``  (Hypersim, up to ~20 m)
      * ``depth-anything/Depth-Anything-V2-Metric-Outdoor-Small-hf`` (Virtual KITTI 2, up to ~80 m)
    Base/Large variants work the same way but are slower.
    """

    def __init__(self, model_id: str, device: str = 'cuda', fp16: bool = True,
                 input_size: int = 518, logger=None):
        from transformers import AutoModelForDepthEstimation

        if device.startswith('cuda') and not torch.cuda.is_available():
            if logger:
                logger.warning('CUDA requested but not available, falling back to CPU (slow)')
            device = 'cpu'
        self.device = torch.device(device)
        self.dtype = torch.float16 if (fp16 and self.device.type == 'cuda') else torch.float32
        self.input_size = int(input_size)

        self.model = AutoModelForDepthEstimation.from_pretrained(model_id, torch_dtype=self.dtype)
        self.model.to(self.device).eval()

        self._mean = torch.tensor(_MEAN, device=self.device).view(1, 3, 1, 1)
        self._std = torch.tensor(_STD, device=self.device).view(1, 3, 1, 1)
        if self.device.type == 'cuda':
            torch.backends.cudnn.benchmark = True

    @property
    def device_name(self) -> str:
        if self.device.type == 'cuda':
            return torch.cuda.get_device_name(self.device)
        return 'cpu'

    @torch.inference_mode()
    def predict(self, bgr: np.ndarray) -> np.ndarray:
        """Return an HxW float32 depth map in meters at the resolution of ``bgr``."""
        h, w = bgr.shape[:2]
        x = torch.from_numpy(np.ascontiguousarray(bgr)).to(self.device, non_blocking=True)
        x = x.permute(2, 0, 1).unsqueeze(0).flip(1).float().div_(255.0)  # BGR -> RGB, [0, 1]

        in_h, in_w = model_input_size(h, w, self.input_size)
        x = F.interpolate(x, size=(in_h, in_w), mode='bicubic', align_corners=False)
        x = ((x - self._mean) / self._std).to(self.dtype)

        depth = self.model(pixel_values=x).predicted_depth  # (1, in_h, in_w), meters
        depth = F.interpolate(depth.unsqueeze(1).float(), size=(h, w),
                              mode='bilinear', align_corners=False)
        return depth[0, 0].cpu().numpy()

    def warmup(self, height: int, width: int, iterations: int = 3) -> float:
        """Run a few dummy inferences (cuDNN autotuning). Returns the last latency in ms."""
        dummy = np.zeros((height, width, 3), dtype=np.uint8)
        dt = 0.0
        for _ in range(iterations):
            t0 = time.perf_counter()
            self.predict(dummy)
            dt = (time.perf_counter() - t0) * 1000.0
        return dt
