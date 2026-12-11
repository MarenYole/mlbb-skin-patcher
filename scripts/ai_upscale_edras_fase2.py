"""Pixel-exact 4x AI Texture Upscaler (RealESRGAN_x4plus_anime_6B on CPU, ZERO pre-blur, ZERO UV drift).

Run via isolated ephemeral environment (leaves repo pyproject.toml / .venv untouched):
  uv run --no-project --extra-index-url https://download.pytorch.org/whl/cpu \
     --with torch --with numpy --with pillow python scripts/ai_upscale_edras_fase2.py

Upscales raw 256x256 AoV TongShuai textures -> crisp 1024x1024:
  - 50704_LiXinTongShuai_Mid_m0__MainTex.png        -> tex_fase2/esrgan_mid_rgb.png
  - 50704_LiXinTongShuai_Alpha_Mid_m0__MainTex.png  -> tex_fase2/esrgan_alpha_rgba.png (RGB + sharp AI alpha!)
  - 50704_LiXinTongShuai_Mid_m0__MetalSmoothTex.png -> tex_fase2/esrgan_mid_ms.png
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image
import torch
import torch.nn as nn
import torch.nn.functional as F

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
TEX_SRC = BASE / "work/edras_extract/tongshuai/textures"
OUT_DIR = BASE / "work/edras_extract/tongshuai/tex_fase2"
OUT_DIR.mkdir(parents=True, exist_ok=True)
WEIGHTS = Path("/home/marenyole/.gemini/antigravity-cli/brain/dbb62905-ca64-4bc1-b22f-98290370ba3e/scratch/models/RealESRGAN_x4plus_anime_6B.pth")


class ResidualDenseBlock(nn.Module):
    def __init__(self, num_feat: int = 64, num_grow_ch: int = 32):
        super().__init__()
        self.conv1 = nn.Conv2d(num_feat, num_grow_ch, 3, 1, 1)
        self.conv2 = nn.Conv2d(num_feat + num_grow_ch, num_grow_ch, 3, 1, 1)
        self.conv3 = nn.Conv2d(num_feat + 2 * num_grow_ch, num_grow_ch, 3, 1, 1)
        self.conv4 = nn.Conv2d(num_feat + 3 * num_grow_ch, num_grow_ch, 3, 1, 1)
        self.conv5 = nn.Conv2d(num_feat + 4 * num_grow_ch, num_feat, 3, 1, 1)
        self.lrelu = nn.LeakyReLU(negative_slope=0.2, inplace=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x1 = self.lrelu(self.conv1(x))
        x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
        x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
        x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
        x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
        return x5 * 0.2 + x


class RRDB(nn.Module):
    def __init__(self, num_feat: int, num_grow_ch: int = 32):
        super().__init__()
        self.rdb1 = ResidualDenseBlock(num_feat, num_grow_ch)
        self.rdb2 = ResidualDenseBlock(num_feat, num_grow_ch)
        self.rdb3 = ResidualDenseBlock(num_feat, num_grow_ch)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.rdb1(x)
        out = self.rdb2(out)
        out = self.rdb3(out)
        return out * 0.2 + x


class RRDBNet(nn.Module):
    def __init__(self, num_in_ch: int = 3, num_out_ch: int = 3, num_feat: int = 64, num_block: int = 6, num_grow_ch: int = 32):
        super().__init__()
        self.conv_first = nn.Conv2d(num_in_ch, num_feat, 3, 1, 1)
        self.body = nn.Sequential(*[RRDB(num_feat, num_grow_ch) for _ in range(num_block)])
        self.conv_body = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_up1 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_up2 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_hr = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_last = nn.Conv2d(num_feat, num_out_ch, 3, 1, 1)
        self.lrelu = nn.LeakyReLU(negative_slope=0.2, inplace=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        feat = self.conv_first(x)
        body_feat = self.conv_body(self.body(feat))
        feat = feat + body_feat
        feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
        feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
        out = self.conv_last(self.lrelu(self.conv_hr(feat)))
        return out


def upscale_rgb(model: nn.Module, im_rgb: Image.Image) -> Image.Image:
    arr = np.asarray(im_rgb, dtype=np.float32) / 255.0
    t = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0)
    with torch.no_grad():
        # Reflect-pad 8px around borders to prevent edge ringing, then crop exact 4x
        t_pad = F.pad(t, (8, 8, 8, 8), mode="reflect")
        out = model(t_pad)[:, :, 32:-32, 32:-32].clamp(0.0, 1.0)
    out_np = (out.squeeze(0).permute(1, 2, 0).numpy() * 255.0 + 0.5).astype(np.uint8)
    return Image.fromarray(out_np, "RGB")


def main():
    print(f"Loading RealESRGAN_x4plus_anime_6B weights from {WEIGHTS}...")
    model = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=6, num_grow_ch=32)
    ckpt = torch.load(str(WEIGHTS), map_location="cpu", weights_only=True)
    sd = ckpt.get("params_ema") or ckpt.get("params") or ckpt
    model.load_state_dict(sd, strict=True)
    model.eval()
    print("Loaded RealESRGAN_x4plus_anime_6B cleanly on CPU!")

    # 1. Mid _MainTex (256 -> 1024 RGB, zero pre-blur!)
    im_mid = Image.open(TEX_SRC / "50704_LiXinTongShuai_Mid_m0__MainTex.png").convert("RGB")
    up_mid = upscale_rgb(model, im_mid)
    up_mid.save(OUT_DIR / "esrgan_mid_rgb.png")
    print(f"  Upscaled Mid diffuse: {im_mid.size} -> {up_mid.size}")

    # 2. Alpha_Mid _MainTex (256 -> 1024 RGB + AI-upscaled crisp Alpha channel!)
    im_a_rgba = Image.open(TEX_SRC / "50704_LiXinTongShuai_Alpha_Mid_m0__MainTex.png").convert("RGBA")
    up_a_rgb = upscale_rgb(model, im_a_rgba.convert("RGB"))
    # Upscale alpha channel through Real-ESRGAN as grayscale RGB for razor-sharp, anti-aliased hair/ink edges!
    a_gray = im_a_rgba.getchannel("A")
    up_a_ch = upscale_rgb(model, Image.merge("RGB", (a_gray, a_gray, a_gray))).convert("L")
    r, g, b = up_a_rgb.split()
    up_a_rgba = Image.merge("RGBA", (r, g, b, up_a_ch))
    up_a_rgba.save(OUT_DIR / "esrgan_alpha_rgba.png")
    print(f"  Upscaled Alpha_Mid diffuse+alpha: {im_a_rgba.size} -> {up_a_rgba.size}")

    # 3. Mid _MetalSmoothTex (256 -> 1024 crisp metallic/roughness boundaries!)
    im_ms = Image.open(TEX_SRC / "50704_LiXinTongShuai_Mid_m0__MetalSmoothTex.png").convert("RGB")
    up_ms = upscale_rgb(model, im_ms)
    up_ms.save(OUT_DIR / "esrgan_mid_ms.png")
    print(f"  Upscaled Mid MetalSmoothTex: {im_ms.size} -> {up_ms.size}")
    print("Real-ESRGAN 4x AI Upscaling complete!")


if __name__ == "__main__":
    main()
