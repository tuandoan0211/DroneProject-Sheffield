"""Cắt ảnh lớn thành ô và đổi tọa độ ô <-> ảnh lớn <-> mặt đất <-> GPS (dùng chung cho mục C)."""
import numpy as np
from pyproj import Transformer
from rasterio.windows import Window

from chung import kenh_rgb, mat_na


def vi_tri(dau, cuoi, canh, buoc):
    """Vị trí bắt đầu các ô trên một chiều. Ô cuối lùi lại cho vừa mép thay vì thò ra ngoài."""
    if cuoi - dau <= canh:
        return [dau]
    v = list(range(dau, cuoi - canh, buoc))
    return v + [cuoi - canh]


def cat_o(anh, vung, canh, buoc):
    """Trả về từng ô: (thông tin, ảnh RGB canh x canh, tỉ lệ pixel hợp lệ).

    vung = (cột đầu, hàng đầu, cột cuối, hàng cuối). Vùng nhỏ hơn ô thì đệm đen bên phải và dưới.
    """
    c0, h0, c1, h1 = vung
    for hang in vi_tri(h0, h1, canh, buoc):
        for cot in vi_tri(c0, c1, canh, buoc):
            rong, cao = min(canh, c1 - cot), min(canh, h1 - hang)
            o = Window(cot, hang, rong, cao)
            m = mat_na(anh, window=o)
            hinh = np.zeros((canh, canh, 3), "uint8")
            hinh[:cao, :rong] = anh.read(kenh_rgb(anh), window=o).transpose(1, 2, 0) * m[..., None]
            tt = {"ten": f"o_h{hang:06d}_c{cot:06d}", "cot": cot, "hang": hang, "rong": rong, "cao": cao,
                  "dem": [0, 0, canh - rong, canh - cao],  # trái, trên, phải, dưới
                  "transform": list(anh.transform @ anh.transform.translation(cot, hang))[:6]}
            yield tt, hinh, float(m.sum()) / (canh * canh)


def o_sang_anh(goc, tt):
    """Pixel trong ô -> pixel trong ảnh lớn: bỏ phần đệm rồi cộng vị trí ô.

    Phải là float64: float32 chỉ giữ khoảng 7 chữ số, không đủ cho tọa độ Y hàng triệu mét.
    """
    goc = np.asarray(goc, dtype="float64")
    return goc - tt["dem"][:2] + [tt["cot"], tt["hang"]]


class DoiToaDo:
    """Pixel ảnh lớn <-> CRS của ảnh <-> kinh, vĩ độ. always_xy: luôn (kinh độ, vĩ độ)."""

    def __init__(self, anh):
        self.affine = anh.transform
        self.gps = Transformer.from_crs(anh.crs, "EPSG:4326", always_xy=True)

    def sang_dat(self, px):
        px = np.asarray(px, dtype="float64")
        return np.column_stack(self.affine @ (px[:, 0], px[:, 1]))

    def sang_gps(self, px):
        d = self.sang_dat(px)
        return np.column_stack(self.gps.transform(d[:, 0], d[:, 1]))

    def ve_pixel(self, lonlat):
        lonlat = np.asarray(lonlat, dtype="float64")
        x, y = self.gps.transform(lonlat[:, 0], lonlat[:, 1], direction="INVERSE")
        return np.column_stack(~self.affine @ (x, y))
