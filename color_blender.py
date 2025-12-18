#!/usr/bin/env python3
import inkex
from inkex import Color

class ColorBlender(inkex.EffectExtension):
    def add_arguments(self, pars):
        pars.add_argument("--blend_color", type=inkex.Color, default=inkex.Color("red"))
        pars.add_argument("--mode", default="multiply")
        pars.add_argument("--attribute", default="fill")

    def effect(self):
        # 获取用户选择的混合颜色的 RGB 值
        # inkex.Color 可能会包含 alpha，我们主要关注 RGB
        blend_rgb = self.options.blend_color.to_rgb()

        # 遍历所有选中的元素
        for elem in self.svg.selection.filter(inkex.ShapeElement):
            style = elem.style
            target_attr = self.options.attribute

            # 获取当前元素的颜色
            current_val = style.get(target_attr)
            
            # 如果元素没有该属性（例如没有填充），则跳过
            if not current_val or current_val == 'none':
                continue

            try:
                # 解析当前颜色
                current_color = inkex.Color(current_val)
                # 如果是像 url(#gradient) 这样的复杂填充，跳过
                if not isinstance(current_color, inkex.Color):
                    continue
            except:
                continue

            # 获取当前颜色的 RGB
            curr_rgb = current_color.to_rgb()

            new_rgb = []
            
            # 执行混合算法
            if self.options.mode == "multiply":
                # 相乘: (A * B) / 255
                new_rgb = [
                    int((curr_rgb[0] * blend_rgb[0]) / 255),
                    int((curr_rgb[1] * blend_rgb[1]) / 255),
                    int((curr_rgb[2] * blend_rgb[2]) / 255)
                ]
            elif self.options.mode == "add":
                # 相加: min(255, A + B)
                new_rgb = [
                    min(255, curr_rgb[0] + blend_rgb[0]),
                    min(255, curr_rgb[1] + blend_rgb[1]),
                    min(255, curr_rgb[2] + blend_rgb[2])
                ]
            else:
                new_rgb = curr_rgb

            # 应用新颜色，保持原有的不透明度
            new_color_hex = '#{:02x}{:02x}{:02x}'.format(*new_rgb)
            elem.style[target_attr] = new_color_hex

if __name__ == '__main__':
    ColorBlender().run()