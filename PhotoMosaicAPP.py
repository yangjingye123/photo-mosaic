import os
import random
import threading
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageOps, ImageEnhance


IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".bmp",
    ".webp", ".tif", ".tiff", ".jfif"
}

# 修改这里即可更换 EXE 的启动密码
APP_PASSWORD = "a1325423527"

CONTACT_TEXT = "源代码、更多软件请联系微信a1325423527"


class CancelledError(Exception):
    pass


def get_image_files(folder, recursive=True):
    files = []

    if recursive:
        for root, _, names in os.walk(folder):
            for name in names:
                ext = os.path.splitext(name)[1].lower()
                if ext in IMAGE_EXTENSIONS:
                    files.append(os.path.join(root, name))
    else:
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            ext = os.path.splitext(name)[1].lower()
            if os.path.isfile(path) and ext in IMAGE_EXTENSIONS:
                files.append(path)

    return sorted(files)


def average_color(image):
    small = image.resize((1, 1), Image.Resampling.BILINEAR)
    return small.getpixel((0, 0))


def color_distance(a, b):
    r1, g1, b1 = a
    r2, g2, b2 = b

    dr = r1 - r2
    dg = g1 - g2
    db = b1 - b2

    return (
        0.299 * dr * dr +
        0.587 * dg * dg +
        0.114 * db * db
    )


def load_tiles(paths, tile_size, color_strength):
    tiles = []

    for path in paths:
        try:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
                image = ImageOps.fit(
                    image,
                    (tile_size, tile_size),
                    method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.5)
                )

                if color_strength > 0:
                    enhancer = ImageEnhance.Color(image)
                    image = enhancer.enhance(1.0 + color_strength / 100)

                image = image.copy()

                tiles.append({
                    "image": image,
                    "color": average_color(image),
                    "path": path
                })

        except Exception:
            continue

    return tiles


def choose_tile(
    tiles,
    target_color,
    usage,
    max_reuse,
    previous_index,
    upper_index,
    avoid_neighbors,
    randomize,
    rng
):
    candidates = []

    for index, tile in enumerate(tiles):
        if max_reuse > 0 and usage[index] >= max_reuse:
            continue

        distance = color_distance(target_color, tile["color"])

        if randomize:
            distance += rng.random() * 80

        candidates.append((distance, index))

    if not candidates:
        candidates = [
            (color_distance(target_color, tile["color"]), index)
            for index, tile in enumerate(tiles)
        ]

    candidates.sort(key=lambda item: item[0])

    if avoid_neighbors:
        for _, index in candidates:
            if index != previous_index and index != upper_index:
                return index

    return candidates[0][1]


def create_mosaic(
    target_path,
    tiles_folder,
    output_path,
    columns,
    tile_size,
    max_reuse,
    recursive,
    avoid_neighbors,
    color_blend,
    randomize,
    cancel_event,
    progress_callback
):
    with Image.open(target_path) as source:
        target = ImageOps.exif_transpose(source).convert("RGB")
        target = target.copy()

    tile_files = get_image_files(tiles_folder, recursive)

    if not tile_files:
        raise ValueError("照片素材文件夹中没有找到可用图片。")

    tiles = load_tiles(tile_files, tile_size, color_blend)

    if not tiles:
        raise ValueError("照片素材无法读取，请检查图片格式。")

    columns = max(1, columns)
    rows = max(1, round(columns * target.height / target.width))

    output_width = columns * tile_size
    output_height = rows * tile_size

    resized_target = target.resize(
        (output_width, output_height),
        Image.Resampling.LANCZOS
    )

    result = Image.new(
        "RGB",
        (output_width, output_height),
        "white"
    )

    usage = [0] * len(tiles)
    rng = random.Random()

    total = rows * columns
    completed = 0

    previous_row = [-1] * columns
    current_row = [-1] * columns

    for row in range(rows):
        if cancel_event.is_set():
            raise CancelledError()

        for col in range(columns):
            if cancel_event.is_set():
                raise CancelledError()

            left = col * tile_size
            top = row * tile_size
            right = left + tile_size
            bottom = top + tile_size

            target_cell = resized_target.crop(
                (left, top, right, bottom)
            )

            target_color = average_color(target_cell)

            previous_index = current_row[col - 1] if col > 0 else -1
            upper_index = previous_row[col]

            selected = choose_tile(
                tiles,
                target_color,
                usage,
                max_reuse,
                previous_index,
                upper_index,
                avoid_neighbors,
                randomize,
                rng
            )

            tile_image = tiles[selected]["image"].copy()

            if color_blend > 0:
                overlay = Image.new(
                    "RGB",
                    (tile_size, tile_size),
                    target_color
                )

                blend_ratio = min(0.35, color_blend / 100)

                tile_image = Image.blend(
                    tile_image,
                    overlay,
                    blend_ratio
                )

            result.paste(tile_image, (left, top))

            usage[selected] += 1
            current_row[col] = selected

            completed += 1

            progress_callback(
                completed / total * 100,
                f"正在生成：{completed}/{total}"
            )

        previous_row, current_row = current_row, [-1] * columns

    output_dir = os.path.dirname(output_path)

    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    extension = os.path.splitext(output_path)[1].lower()

    if extension not in {
        ".jpg", ".jpeg", ".png", ".webp", ".bmp"
    }:
        output_path += ".jpg"
        extension = ".jpg"

    if extension in {".jpg", ".jpeg"}:
        result.save(
            output_path,
            "JPEG",
            quality=95,
            optimize=True
        )
    elif extension == ".webp":
        result.save(
            output_path,
            "WEBP",
            quality=95,
            method=6
        )
    else:
        result.save(output_path)

    return output_path, rows, columns, len(tiles)


class MosaicApp:
    def __init__(self, root):
        self.root = root
        self.root.title("照片马赛克 / 照片拼贴工具")

        # 增大窗口，避免开始按钮被挤出窗口
        self.root.geometry("1000x820")
        self.root.minsize(900, 720)

        self.cancel_event = threading.Event()

        self.target_var = tk.StringVar()
        self.tiles_var = tk.StringVar()

        self.output_var = tk.StringVar(
            value=os.path.join(
                os.getcwd(),
                "mosaic_output.jpg"
            )
        )

        self.columns_var = tk.IntVar(value=50)
        self.tile_size_var = tk.IntVar(value=64)
        self.max_reuse_var = tk.IntVar(value=0)
        self.color_blend_var = tk.IntVar(value=8)

        self.recursive_var = tk.BooleanVar(value=True)
        self.avoid_neighbors_var = tk.BooleanVar(value=True)
        self.randomize_var = tk.BooleanVar(value=False)

        self.build_ui()

    def build_ui(self):
        style = ttk.Style(self.root)

        style.configure(
            "LargeStart.TButton",
            font=("Microsoft YaHei", 14, "bold"),
            padding=(22, 12)
        )

        main = ttk.Frame(self.root, padding=24)
        main.pack(fill="both", expand=True)

        title = ttk.Label(
            main,
            text="照片马赛克 / 照片拼贴工具",
            font=("Microsoft YaHei", 18, "bold")
        )

        title.pack(anchor="w", pady=(0, 16))

        self.add_path_row(
            main,
            "目标大图：",
            self.target_var,
            self.choose_target
        )

        self.add_path_row(
            main,
            "小照片文件夹：",
            self.tiles_var,
            self.choose_tiles_folder
        )

        self.add_path_row(
            main,
            "输出文件：",
            self.output_var,
            self.choose_output
        )

        settings = ttk.LabelFrame(
            main,
            text="生成设置",
            padding=12
        )

        settings.pack(fill="x", pady=12)

        self.add_number_row(
            settings,
            "图片列数：",
            self.columns_var,
            10,
            300
        )

        self.add_number_row(
            settings,
            "小图尺寸：",
            self.tile_size_var,
            16,
            256
        )

        self.add_number_row(
            settings,
            "单张最大重复次数：",
            self.max_reuse_var,
            0,
            1000,
            hint="0 表示不限制"
        )

        self.add_number_row(
            settings,
            "色彩融合强度：",
            self.color_blend_var,
            0,
            30,
            hint="0-30"
        )

        options = ttk.LabelFrame(
            main,
            text="其他选项",
            padding=12
        )

        options.pack(fill="x", pady=4)

        ttk.Checkbutton(
            options,
            text="递归读取子文件夹",
            variable=self.recursive_var
        ).pack(anchor="w")

        ttk.Checkbutton(
            options,
            text="避免相邻位置使用相同照片",
            variable=self.avoid_neighbors_var
        ).pack(anchor="w")

        ttk.Checkbutton(
            options,
            text="随机化相近颜色的照片",
            variable=self.randomize_var
        ).pack(anchor="w")

        info = ttk.Label(
            main,
            text=(
                "建议：目标大图越清晰，小照片数量越多，合成效果越好。"
                "照片只会在本地处理，不会上传到网络。"
            ),
            foreground="#555555",
            wraplength=680
        )

        info.pack(anchor="w", pady=12)

        self.progress = ttk.Progressbar(
            main,
            orient="horizontal",
            mode="determinate",
            maximum=100
        )

        self.progress.pack(fill="x", pady=(8, 4))

        self.status_label = ttk.Label(
            main,
            text="请选择目标图片和照片素材文件夹。",
            foreground="#555555"
        )

        self.status_label.pack(anchor="w")

        buttons = ttk.Frame(main)
        buttons.pack(fill="x", pady=16)

        self.start_button = ttk.Button(
            buttons,
            text="开始生成",
            command=self.start_generation,
            style="LargeStart.TButton"
        )

        self.start_button.pack(
            side="left",
            ipadx=12
        )

        self.cancel_button = ttk.Button(
            buttons,
            text="取消",
            command=self.cancel_generation,
            state="disabled"
        )

        self.cancel_button.pack(
            side="left",
            padx=8
        )

        contact = ttk.Label(
            main,
            text=CONTACT_TEXT,
            font=("Microsoft YaHei", 14, "bold"),
            foreground="#1f4e79"
        )

        contact.pack(
            anchor="center",
            pady=(8, 0)
        )

    def add_path_row(
        self,
        parent,
        label,
        variable,
        command
    ):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=5)

        ttk.Label(
            row,
            text=label,
            width=16
        ).pack(side="left")

        ttk.Entry(
            row,
            textvariable=variable
        ).pack(
            side="left",
            fill="x",
            expand=True
        )

        ttk.Button(
            row,
            text="浏览",
            command=command
        ).pack(
            side="left",
            padx=(8, 0)
        )

    def add_number_row(
        self,
        parent,
        label,
        variable,
        minimum,
        maximum,
        hint=""
    ):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)

        ttk.Label(
            row,
            text=label,
            width=22
        ).pack(side="left")

        spinbox = ttk.Spinbox(
            row,
            from_=minimum,
            to=maximum,
            textvariable=variable,
            width=10
        )

        spinbox.pack(side="left")

        if hint:
            ttk.Label(
                row,
                text=hint,
                foreground="#666666"
            ).pack(
                side="left",
                padx=8
            )

    def choose_target(self):
        path = filedialog.askopenfilename(
            title="选择目标大图",
            filetypes=[
                (
                    "图片文件",
                    "*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff"
                ),
                ("所有文件", "*.*")
            ]
        )

        if path:
            self.target_var.set(path)

    def choose_tiles_folder(self):
        path = filedialog.askdirectory(
            title="选择小照片文件夹"
        )

        if path:
            self.tiles_var.set(path)

    def choose_output(self):
        path = filedialog.asksaveasfilename(
            title="选择输出文件",
            defaultextension=".jpg",
            filetypes=[
                ("JPEG 图片", "*.jpg"),
                ("PNG 图片", "*.png"),
                ("WEBP 图片", "*.webp"),
                ("所有文件", "*.*")
            ]
        )

        if path:
            self.output_var.set(path)

    def start_generation(self):
        target_path = self.target_var.get().strip()
        tiles_folder = self.tiles_var.get().strip()
        output_path = self.output_var.get().strip()

        if not os.path.isfile(target_path):
            messagebox.showerror(
                "错误",
                "请选择有效的目标大图。"
            )
            return

        if not os.path.isdir(tiles_folder):
            messagebox.showerror(
                "错误",
                "请选择有效的小照片文件夹。"
            )
            return

        if not output_path:
            messagebox.showerror(
                "错误",
                "请选择输出文件位置。"
            )
            return

        try:
            columns = int(self.columns_var.get())
            tile_size = int(self.tile_size_var.get())
            max_reuse = int(self.max_reuse_var.get())
            color_blend = int(self.color_blend_var.get())

            if columns < 10 or columns > 300:
                raise ValueError(
                    "列数必须在 10 到 300 之间。"
                )

            if tile_size < 16 or tile_size > 256:
                raise ValueError(
                    "小图尺寸必须在 16 到 256 之间。"
                )

            if max_reuse < 0:
                raise ValueError(
                    "最大重复次数不能小于 0。"
                )

            if color_blend < 0 or color_blend > 30:
                raise ValueError(
                    "色彩融合强度必须在 0 到 30 之间。"
                )

        except ValueError as error:
            messagebox.showerror(
                "参数错误",
                str(error)
            )
            return

        self.start_button.config(state="disabled")
        self.cancel_button.config(state="normal")
        self.progress["value"] = 0
        self.status_label.config(
            text="正在准备照片素材……"
        )

        self.cancel_event.clear()

        thread = threading.Thread(
            target=self.run_generation,
            args=(
                target_path,
                tiles_folder,
                output_path,
                columns,
                tile_size,
                max_reuse,
                self.recursive_var.get(),
                self.avoid_neighbors_var.get(),
                color_blend,
                self.randomize_var.get()
            ),
            daemon=True
        )

        thread.start()

    def run_generation(
        self,
        target_path,
        tiles_folder,
        output_path,
        columns,
        tile_size,
        max_reuse,
        recursive,
        avoid_neighbors,
        color_blend,
        randomize
    ):
        try:
            result = create_mosaic(
                target_path=target_path,
                tiles_folder=tiles_folder,
                output_path=output_path,
                columns=columns,
                tile_size=tile_size,
                max_reuse=max_reuse,
                recursive=recursive,
                avoid_neighbors=avoid_neighbors,
                color_blend=color_blend,
                randomize=randomize,
                cancel_event=self.cancel_event,
                progress_callback=self.update_progress
            )

            self.root.after(
                0,
                lambda: self.generation_finished(result)
            )

        except CancelledError:
            self.root.after(
                0,
                lambda: self.generation_cancelled()
            )

        except Exception as error:
            traceback.print_exc()

            self.root.after(
                0,
                lambda: self.generation_failed(str(error))
            )

    def update_progress(self, value, text):
        self.root.after(
            0,
            lambda: (
                self.progress.configure(value=value),
                self.status_label.configure(text=text)
            )
        )

    def generation_finished(self, result):
        output_path, rows, columns, tile_count = result

        self.start_button.config(state="normal")
        self.cancel_button.config(state="disabled")
        self.progress["value"] = 100
        self.status_label.config(text="生成完成。")

        messagebox.showinfo(
            "生成完成",
            (
                f"输出文件：\n{output_path}\n\n"
                f"布局：{columns} 列 × {rows} 行\n"
                f"使用素材：{tile_count} 张"
            )
        )

    def generation_cancelled(self):
        self.start_button.config(state="normal")
        self.cancel_button.config(state="disabled")
        self.status_label.config(text="已取消生成。")

    def generation_failed(self, error):
        self.start_button.config(state="normal")
        self.cancel_button.config(state="disabled")
        self.status_label.config(text="生成失败。")

        messagebox.showerror(
            "生成失败",
            error
        )

    def cancel_generation(self):
        self.cancel_event.set()
        self.status_label.config(
            text="正在取消，请稍候……"
        )


def main():
    root = tk.Tk()

    # 启动时先验证密码
    root.withdraw()

    password = simpledialog.askstring(
        "启动验证",
        "请输入密码\n提示：密码请联系微信号：a1325423527",
        show="*",
        parent=root
    )

    if password != APP_PASSWORD:
        messagebox.showerror(
            "无法启动",
            "密码错误，程序将退出。\n"
            "提示：密码请联系微信号：a1325423527",
            parent=root
        )

        root.destroy()
        return

    try:
        root.tk.call(
            "source",
            "azure",
            "dark"
        )
    except tk.TclError:
        pass

    MosaicApp(root)

    # 默认最大化，确保开始生成按钮可见
    try:
        root.state("zoomed")
    except tk.TclError:
        pass

    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()
