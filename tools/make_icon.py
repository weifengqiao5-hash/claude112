"""生成小土豆原创卡通图标。

输出文件：
- xiaotudou/assets/icon.png（256x256）
- packaging/icon.ico（包含 16/32/48/64/128/256 多尺寸）

本脚本仅在开发和打包阶段使用，依赖 Pillow（请勿写入运行期依赖文件）。
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
PNG_PATH = ROOT / "xiaotudou" / "assets" / "icon.png"
ICO_PATH = ROOT / "packaging" / "icon.ico"

ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

# 配色方案：与界面主色土豆金 #E0A84A 协调
COLOR_OUTLINE = (92, 56, 20, 255)  # 暖深棕描边
COLOR_BODY = (224, 168, 74, 255)  # 土豆金主色 #E0A84A
COLOR_SHADOW = (196, 131, 41, 255)  # 底部暖棕阴影
COLOR_HIGHLIGHT = (244, 204, 120, 255)  # 左上柔和亮面
COLOR_SPECULAR = (255, 244, 206, 255)  # 高光点
COLOR_DIMPLE_LIGHT = (205, 148, 56, 255)  # 亮面土豆小斑点
COLOR_DIMPLE_DARK = (168, 108, 30, 255)  # 暗面土豆小斑点
COLOR_EYE = (59, 33, 12, 255)  # 眼睛与笑脸深棕
COLOR_CHEEK = (240, 134, 104, 255)  # 暖红腮红
COLOR_WHITE = (255, 255, 255, 255)  # 眼神高光
COLOR_LEAF_DARK = (59, 99, 30, 255)  # 嫩芽描边
COLOR_LEAF_FILL = (124, 179, 66, 255)  # 嫩芽主体绿
COLOR_LEAF_LIGHT = (164, 212, 104, 255)  # 嫩芽亮面


def _potato_contour(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    steps: int = 180,
) -> list[tuple[float, float]]:
    """生成圆润、略带有机弧度的土豆轮廓点集。"""
    pts: list[tuple[float, float]] = []
    for i in range(steps):
        theta = 2.0 * math.pi * i / steps
        # 底部略宽圆润、顶部微收，呈现自然可爱的土豆外形
        scale = (
            1.0
            + 0.045 * math.sin(theta)
            + 0.030 * math.cos(2.0 * theta - 0.45)
            - 0.018 * math.sin(3.0 * theta)
        )
        x = cx + rx * scale * math.cos(theta)
        y = cy + ry * scale * math.sin(theta)
        pts.append((x, y))
    return pts


def _rotated_ellipse_points(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    angle_deg: float,
    steps: int = 64,
) -> list[tuple[float, float]]:
    """生成旋转椭圆的多边形点集，用于绘制小嫩芽叶片和光泽。"""
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    pts: list[tuple[float, float]] = []
    for i in range(steps):
        t = 2.0 * math.pi * i / steps
        lx = rx * math.cos(t)
        ly = ry * math.sin(t)
        x = cx + lx * cos_a - ly * sin_a
        y = cy + lx * sin_a + ly * cos_a
        pts.append((x, y))
    return pts


def _draw_thick_closed_polygon(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    color: tuple[int, int, int, int],
    width: int,
) -> None:
    """用圆角连接绘制闭合粗描边，避免折线拐角出现锯齿。"""
    closed = [*pts, pts[0]]
    draw.line(closed, fill=color, width=width, joint="curve")


def _draw_sprout(canvas: Image.Image) -> None:
    """在土豆头顶绘制两片小嫩芽，提升小尺寸下的辨识度。"""
    draw = ImageDraw.Draw(canvas, "RGBA")

    # 茎干
    stem_pts = [(512, 295), (512, 180)]
    draw.line(stem_pts, fill=COLOR_LEAF_DARK, width=32)
    draw.line(stem_pts, fill=COLOR_LEAF_FILL, width=14)

    # 左右两片小叶子
    leaves = [
        (430, 178, 86, 46, 26),
        (594, 178, 86, 46, -26),
    ]
    for cx, cy, rx, ry, angle in leaves:
        outer = _rotated_ellipse_points(cx, cy, rx + 12, ry + 12, angle)
        inner = _rotated_ellipse_points(cx, cy, rx, ry, angle)
        shine = _rotated_ellipse_points(cx, cy - 8, rx * 0.55, ry * 0.42, angle)
        draw.polygon(outer, fill=COLOR_LEAF_DARK)
        draw.polygon(inner, fill=COLOR_LEAF_FILL)
        draw.polygon(shine, fill=COLOR_LEAF_LIGHT)


def _draw_smile(canvas: Image.Image) -> None:
    """绘制带圆润端点的笑脸嘴角。"""
    draw = ImageDraw.Draw(canvas, "RGBA")
    cx, cy = 512, 592
    rx, ry = 82, 66
    stroke = 26
    half = stroke / 2.0

    # 使用多段圆点平滑拟合微笑弧线，确保两端自然圆润
    start_deg = 22.0
    end_deg = 158.0
    segments = 48
    for i in range(segments + 1):
        deg = start_deg + (end_deg - start_deg) * (i / segments)
        rad = math.radians(deg)
        x = cx + rx * math.cos(rad)
        y = cy + ry * math.sin(rad)
        draw.ellipse((x - half, y - half, x + half, y + half), fill=COLOR_EYE)


def render_icon(size: int = 1024) -> Image.Image:
    """以高分辨率绘制小土豆卡通图标，返回 RGBA 图像。"""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # 1. 头顶小嫩芽
    _draw_sprout(canvas)

    # 2. 土豆主体遮罩
    body_pts = _potato_contour(cx=512, cy=578, rx=374, ry=322)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).polygon(body_pts, fill=255)

    # 3. 土豆主体填充、明暗层次与小斑点（限制在主体轮廓内）
    body_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    body_draw = ImageDraw.Draw(body_layer, "RGBA")
    body_draw.rectangle((0, 0, size, size), fill=COLOR_BODY)

    # 底部暖色阴影，增加圆润立体感
    body_draw.ellipse((85, 675, 965, 1030), fill=COLOR_SHADOW)
    # 柔和的亮面区域
    body_draw.ellipse((150, 235, 760, 575), fill=COLOR_HIGHLIGHT)
    # 左上小高光斑
    specular_pts = _rotated_ellipse_points(328, 370, 74, 34, -26)
    body_draw.polygon(specular_pts, fill=COLOR_SPECULAR)

    # 边缘少量土豆小斑点（避开面部，保持表情清爽且完全不透明）
    dimples = [
        (235, 480, 22, 14, -20, COLOR_DIMPLE_LIGHT),
        (786, 468, 24, 15, 18, COLOR_DIMPLE_LIGHT),
        (742, 756, 28, 16, -15, COLOR_DIMPLE_DARK),
        (268, 750, 20, 13, 14, COLOR_DIMPLE_DARK),
    ]
    for dx, dy, drx, dry, angle, color in dimples:
        body_draw.polygon(_rotated_ellipse_points(dx, dy, drx, dry, angle), fill=color)

    canvas.paste(body_layer, (0, 0), mask)

    # 4. 轮廓描边
    outline_draw = ImageDraw.Draw(canvas, "RGBA")
    _draw_thick_closed_polygon(outline_draw, body_pts, COLOR_OUTLINE, width=30)

    # 5. 表情：双眼、眼神高光、腮红、笑脸
    for ex in (384, 640):
        ey = 552
        er = 37
        outline_draw.ellipse((ex - er, ey - er, ex + er, ey + er), fill=COLOR_EYE)
        # 主高光点
        outline_draw.ellipse((ex - 20, ey - 22, ex + 2, ey), fill=COLOR_WHITE)
        # 副高光点
        outline_draw.ellipse((ex + 6, ey + 6, ex + 18, ey + 18), fill=COLOR_WHITE)

    # 腮红
    outline_draw.ellipse((264, 592, 364, 648), fill=COLOR_CHEEK)
    outline_draw.ellipse((660, 592, 760, 648), fill=COLOR_CHEEK)

    # 笑脸
    _draw_smile(canvas)

    return canvas


def generate_icons() -> tuple[Path, Path]:
    """生成 PNG 与多尺寸 ICO 图标文件并返回路径。"""
    master = render_icon(1024)

    PNG_PATH.parent.mkdir(parents=True, exist_ok=True)
    png_256 = master.resize((256, 256), Image.Resampling.LANCZOS)
    png_256.save(PNG_PATH, format="PNG")

    ICO_PATH.parent.mkdir(parents=True, exist_ok=True)
    # 从高分辨率主图直接缩放到各目标尺寸，确保小尺寸图标清晰锐利
    master.save(ICO_PATH, format="ICO", sizes=ICO_SIZES)

    return PNG_PATH, ICO_PATH


def main() -> int:
    png_path, ico_path = generate_icons()
    print(f"已生成图标：{png_path}")
    print(f"已生成多尺寸图标：{ico_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
