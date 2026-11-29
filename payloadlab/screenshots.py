"""Windows screenshots limited to windows owned by this process."""

from pathlib import Path


MAX_SCREENSHOT_PIXELS = 12_000_000


def _png_from_rgb(width, height, pixels):
    """Encode RGB pixels as PNG using only the standard library."""
    import struct
    import zlib
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise ValueError("Invalid screenshot size.")
    if width * height > MAX_SCREENSHOT_PIXELS or len(pixels) != width * height * 3:
        raise ValueError("Screenshot size exceeds the supported limit.")
    stride = width * 3
    raw = b"".join(b"\x00" + pixels[index:index + stride] for index in range(0, len(pixels), stride))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def capture_window_png(window_id, path, include_frame=True, restore_minimized=False):
    """Capture only a window owned by this process, never the user's desktop.

    Call from a worker while the GUI event loop remains active.
    """
    import ctypes
    import os
    from ctypes import wintypes
    if os.name != "nt":
        raise ValueError("Window screenshots currently require Windows.")
    if type(window_id) is not int or window_id <= 0:
        raise ValueError("A valid application window is required.")
    if type(include_frame) is not bool:
        raise ValueError("Choose whether to include the window frame.")
    if type(restore_minimized) is not bool:
        raise ValueError("Choose whether to restore the application's own window.")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    handle = ctypes.c_void_p
    user32.IsWindow.argtypes = [handle]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [handle]
    user32.IsIconic.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [handle, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.GetAncestor.argtypes = [handle, wintypes.UINT]
    user32.GetAncestor.restype = handle
    user32.GetWindowThreadProcessId.argtypes = [handle, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowRect.argtypes = [handle, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetWindowDC.argtypes = [handle]
    user32.GetWindowDC.restype = handle
    user32.ReleaseDC.argtypes = [handle, handle]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.PrintWindow.argtypes = [handle, handle, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    gdi32.CreateCompatibleDC.argtypes = [handle]
    gdi32.CreateCompatibleDC.restype = handle
    gdi32.CreateCompatibleBitmap.argtypes = [handle, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = handle
    gdi32.SelectObject.argtypes = [handle, handle]
    gdi32.SelectObject.restype = handle
    gdi32.DeleteObject.argtypes = [handle]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [handle]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [handle, handle, wintypes.UINT, wintypes.UINT,
                               ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int

    hwnd = handle(window_id)
    if not user32.IsWindow(hwnd):
        raise ValueError("The application window is no longer available.")
    if include_frame:
        hwnd = user32.GetAncestor(hwnd, 2)
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    if owner.value != os.getpid():
        raise ValueError("Screenshots are limited to this application's own windows.")
    if user32.IsIconic(hwnd) and restore_minimized:
        user32.ShowWindow(hwnd, 9)
    if user32.IsIconic(hwnd):
        raise ValueError("Restore the application window before saving a screenshot.")
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise OSError("Could not read the window size.")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if min(width, height) <= 0 or width * height > MAX_SCREENSHOT_PIXELS:
        raise ValueError("The window is too large or unavailable for capture.")

    class BitmapHeader(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
            ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
            ("image_size", wintypes.DWORD), ("x_ppm", wintypes.LONG), ("y_ppm", wintypes.LONG),
            ("colors_used", wintypes.DWORD), ("colors_important", wintypes.DWORD),
        ]

    window_dc = memory_dc = bitmap = old_bitmap = None
    selected = False
    try:
        window_dc = user32.GetWindowDC(hwnd)
        if not window_dc:
            raise OSError("Could not access the application window.")
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        if not memory_dc or not bitmap:
            raise OSError("Could not allocate a screenshot.")
        old_bitmap = gdi32.SelectObject(memory_dc, bitmap)
        if not old_bitmap or old_bitmap == ctypes.c_void_p(-1).value:
            raise OSError("Could not prepare the screenshot.")
        selected = True
        if not user32.PrintWindow(hwnd, memory_dc, 0):
            raise OSError("Windows could not render this application screenshot.")
        gdi32.SelectObject(memory_dc, old_bitmap)
        selected = False
        header = BitmapHeader()
        header.size = ctypes.sizeof(BitmapHeader)
        header.width, header.height = width, -height
        header.planes, header.bits = 1, 32
        header.image_size = width * height * 4
        buffer = ctypes.create_string_buffer(header.image_size)
        if gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0) != height:
            raise OSError("Could not read screenshot pixels.")
        bgra = bytes(buffer)
        rgb = bytearray(width * height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
        black = sum(rgb[index:index + 3] == b"\x00\x00\x00" for index in range(0, len(rgb), 3))
        if black > width * height / 4:
            raise ValueError("The window was not fully rendered. Keep the application visible and try again.")
        data = _png_from_rgb(width, height, bytes(rgb))
    finally:
        if selected and memory_dc and old_bitmap:
            gdi32.SelectObject(memory_dc, old_bitmap)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        if window_dc:
            user32.ReleaseDC(hwnd, window_dc)
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as handle_file:
        handle_file.write(data)
    return destination.resolve()
