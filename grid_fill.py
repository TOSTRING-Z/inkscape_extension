import sys
import base64
import os
import re
from io import BytesIO
import numpy as np
from PIL import Image, ImageFile
import inkex
# 显式导入 Inkscape 1.0+ API 的形状类
from inkex import Rectangle, PathElement, Circle, Ellipse, Polygon, Group, Image as SvgImage

# 允许加载截断的图片
ImageFile.LOAD_TRUNCATED_IMAGES = True

class BitmapGridFill(inkex.EffectExtension):
    
    def add_arguments(self, pars):
        pars.add_argument("--input_tab", default="source")
        pars.add_argument("--reference_bitmap", default="", help="参考位图ID")
        pars.add_argument("--target_group", default="", help="目标组ID")
        pars.add_argument("--sample_method", default="center", choices=["center", "average", "median"])
        pars.add_argument("--blur_radius", type=int, default=0) 
        pars.add_argument("--remove_stroke", type=inkex.Boolean, default=True)
        pars.add_argument("--y_offset", type=float, default=0.0)

    def get_image_data(self, elem):
        """从Image元素提取PIL Image对象"""
        href = elem.get('xlink:href') or elem.get('href')
        if not href:
            return None

        try:
            # 处理 Base64 数据
            if href.startswith('data:'):
                match = re.match(r'data:image/(?P<fmt>\w+);base64,(?P<data>.*)', href, re.DOTALL | re.IGNORECASE)
                if match:
                    return Image.open(BytesIO(base64.b64decode(match.group('data'))))
            # 处理本地文件路径
            else:
                svg_dir = os.path.dirname(self.options.input_file) if self.options.input_file else '.'
                path = os.path.join(svg_dir, href)
                if os.path.exists(path):
                    return Image.open(path)
                elif os.path.exists(href): # 尝试绝对路径
                    return Image.open(href)
        except Exception as e:
            inkex.errormsg(f"加载图片失败: {e}")
        return None

    def get_color_from_array(self, img_arr, coords, method="center"):
        """从numpy数组中采样颜色"""
        h, w = img_arr.shape[:2]
        x1, y1, x2, y2 = coords

        # 坐标限制在图片范围内
        ix1, iy1 = np.clip([x1, y1], 0, [w, h]).astype(int)
        ix2, iy2 = np.clip([x2, y2], 0, [w, h]).astype(int)

        # 确保选取区域至少为1x1像素
        if ix2 <= ix1: ix2 = ix1 + 1
        if iy2 <= iy1: iy2 = iy1 + 1
        
        # 防止越界
        if ix1 >= w: ix1 = w - 1
        if iy1 >= h: iy1 = h - 1

        try:
            if method == "center":
                cx, cy = (ix1 + ix2) // 2, (iy1 + iy2) // 2
                return img_arr[min(cy, h-1), min(cx, w-1)]
            
            # 区域采样
            region = img_arr[iy1:iy2, ix1:ix2]
            if region.size == 0: return (0, 0, 0)

            if method == "average":
                return np.mean(region, axis=(0, 1)).astype(int)
            elif method == "median":
                return np.median(region, axis=(0, 1)).astype(int)
        except IndexError:
            pass
            
        return (0, 0, 0) # Fallback

    def get_target_shapes(self):
        """获取所有需要填充的矢量形状"""
        targets = []
        
        # 使用导入的具体类，而不是不存在的 inkex.Rect
        shape_types = (Rectangle, PathElement, Circle, Ellipse, Polygon)
        
        # 1. 优先查找选中的形状
        for elem in self.svg.selection.values():
            if isinstance(elem, shape_types):
                targets.append(elem)
            elif isinstance(elem, Group):
                targets.extend(elem.xpath('.//svg:rect | .//svg:path | .//svg:circle | .//svg:ellipse | .//svg:polygon'))

        # 2. 如果没有选中形状，尝试使用 target_group ID
        if not targets and self.options.target_group:
            group = self.svg.getElementById(self.options.target_group)
            if group is not None: # 显式检查非空
                targets.extend(group.xpath('.//svg:rect | .//svg:path | .//svg:circle | .//svg:ellipse | .//svg:polygon'))

        # 3. 过滤掉参考图片本身
        ref_id = self.options.reference_bitmap
        if ref_id:
            targets = [t for t in targets if t.get('id') != ref_id]
            
        return targets

    def effect(self):
        # --- 步骤 1: 获取源图片 ---
        image_elem = None
        if self.options.reference_bitmap:
            image_elem = self.svg.getElementById(self.options.reference_bitmap)
        
        if image_elem is None:
            # 如果未指定，尝试查找选中的图片
            images = [e for e in self.svg.selection.values() if isinstance(e, SvgImage)]
            if images:
                image_elem = images[0]

        if image_elem is None or not isinstance(image_elem, SvgImage):
            inkex.errormsg("请选择一个位图或提供正确的位图ID。")
            return

        pil_img = self.get_image_data(image_elem)
        if pil_img is None:
            return

        # --- 步骤 2: 准备图片数据 ---
        if pil_img.mode != 'RGBA':
            pil_img = pil_img.convert('RGBA')
        
        bg = Image.new('RGB', pil_img.size, (255, 255, 255))
        bg.paste(pil_img, mask=pil_img.split()[3])
        img_array = np.array(bg)
        img_h, img_w = img_array.shape[:2]

        # --- 步骤 3: 获取目标形状并计算整体边界 ---
        shapes = self.get_target_shapes()
        if not shapes:
            return

        shape_data = []
        union_bbox = None

        for elem in shapes:
            bbox = elem.bounding_box(elem.composed_transform())
            if bbox is not None:
                shape_data.append((elem, bbox))
                if union_bbox is None:
                    union_bbox = bbox
                else:
                    union_bbox += bbox 

        if not union_bbox or union_bbox.width == 0 or union_bbox.height == 0:
            return

        # --- 步骤 4: 遍历填充 ---
        min_x, min_y = union_bbox.left, union_bbox.top
        g_w, g_h = union_bbox.width, union_bbox.height
        mapped_top = min_y + self.options.y_offset

        for elem, bbox in shape_data:
            n_x1 = (bbox.left - min_x) / g_w
            n_y1 = (bbox.top - mapped_top) / g_h
            n_x2 = (bbox.right - min_x) / g_w
            n_y2 = (bbox.bottom - mapped_top) / g_h

            coords = (n_x1 * img_w, n_y1 * img_h, n_x2 * img_w, n_y2 * img_h)

            color = self.get_color_from_array(img_array, coords, self.options.sample_method)
            
            elem.style['fill'] = f'#{color[0]:02x}{color[1]:02x}{color[2]:02x}'
            if self.options.remove_stroke:
                elem.style['stroke'] = 'none'

if __name__ == '__main__':
    BitmapGridFill().run()