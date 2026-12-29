"""Phần dùng chung: cấu hình, tìm dữ liệu, lưu theo lần chạy, đọc raster theo khối.

Không ghi cứng tọa độ, kích thước hay tên ảnh của khu vực nào. Mọi thứ về lưới ảnh
đều đọc từ chính file TIFF.
"""
import hashlib
import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import ColorInterp
from rasterio.windows import Window

GOC = Path(__file__).resolve().parent.parent
# Test đặt SHEFFIELD_DATA sang thư mục tạm để dữ liệu giả không lẫn vào data/ thật.
DATA = Path(os.environ.get("SHEFFIELD_DATA", GOC / "data")).resolve()

os.environ.setdefault("GDAL_CACHEMAX", "256")  # MB, cho máy ít RAM
for luong in (sys.stdout, sys.stderr):         # cửa sổ lệnh Windows hay lỗi chữ có dấu
    if hasattr(luong, "reconfigure"):
        luong.reconfigure(encoding="utf-8", errors="replace")


class ThieuDuLieu(SystemExit):
    """Dừng với thông báo dễ hiểu khi thiếu đầu vào."""


def cau_hinh():
    with open(GOC / "cau_hinh.json", encoding="utf-8") as f:
        return json.load(f)


# ---------- Tìm ảnh trực giao và nhận dạng nguồn ----------

def tim_tiff():
    """Ảnh trực giao gốc: odm_orthophoto.tif, hoặc file TIFF duy nhất trong thư mục."""
    thu_muc = DATA / "orthophoto"
    chuan = thu_muc / "odm_orthophoto.tif"
    if chuan.exists():
        return chuan
    co = sorted(p for p in thu_muc.glob("*") if p.suffix.lower() in (".tif", ".tiff"))
    if len(co) == 1:
        return co[0]
    if co:
        raise ThieuDuLieu(f"Có {len(co)} file TIFF trong {thu_muc}, không rõ dùng file nào. "
                          "Đặt tên file đúng là odm_orthophoto.tif.")
    raise ThieuDuLieu(f"CHỜ DỮ LIỆU: chưa có {chuan}. Xem README.md để tạo ảnh trực giao.")


def sha256(duong_dan):
    bam = hashlib.sha256()
    with open(duong_dan, "rb") as f:
        while khoi := f.read(1 << 20):
            bam.update(khoi)
    return bam.hexdigest()


def thong_tin_nguon(tiff):
    """Tên, cỡ và SHA-256 của ảnh gốc, để mọi lớp kết quả ghi rõ sinh ra từ ảnh nào."""
    return {"ten": Path(tiff).name, "byte": Path(tiff).stat().st_size, "sha256": sha256(tiff)}


# ---------- Lưu kết quả theo lần chạy ----------

def ghi_json(duong_dan, noi_dung):
    """Ghi qua file tạm rồi đổi tên, để web không bao giờ đọc phải file dở dang."""
    duong_dan = Path(duong_dan)
    tam = duong_dan.with_name(duong_dan.name + ".tmp")
    tam.write_text(json.dumps(noi_dung, ensure_ascii=False, indent=2), encoding="utf-8")
    tam.replace(duong_dan)


def doc_json(duong_dan):
    return json.loads(Path(duong_dan).read_text(encoding="utf-8"))


def lan_chay(nhom, ten=None):
    """Tạo thư mục mới data/<nhóm>/<thời gian>. Đã có thì báo lỗi, không ghi đè."""
    ten = ten or datetime.now().strftime("%Y%m%d_%H%M%S")
    thu_muc = DATA / nhom / ten
    if thu_muc.exists():
        raise SystemExit(f"{thu_muc} đã có. Chọn tên khác bằng --lan, script không ghi đè kết quả cũ.")
    thu_muc.mkdir(parents=True)
    return thu_muc


def doc_hien_hanh():
    """hien_hanh.json cho biết web đang dùng kết quả của lần chạy nào cho từng lớp."""
    f = DATA / "hien_hanh.json"
    return doc_json(f) if f.exists() else {}


def dat_hien_hanh(lop, duong_dan, nguon, **them):
    """Trỏ một lớp sang kết quả mới. Kết quả cũ vẫn nằm nguyên trong thư mục của nó."""
    tat_ca = doc_hien_hanh()
    tat_ca[lop] = {"file": Path(duong_dan).resolve().relative_to(DATA).as_posix(),
                   "nguon_sha256": nguon["sha256"],
                   "luc": datetime.now().isoformat(timespec="seconds"), **them}
    ghi_json(DATA / "hien_hanh.json", tat_ca)


def lay_lop(lop):
    muc = doc_hien_hanh().get(lop)
    if not muc or not (DATA / muc["file"]).exists():
        raise ThieuDuLieu(f"CHỜ DỮ LIỆU: chưa có lớp '{lop}'. Chạy bước tạo lớp này trước.")
    return DATA / muc["file"], muc


# ---------- Raster ----------

def cac_khoi(rong, cao, canh=1024):
    """Chia ảnh thành các khối nhỏ để không phải nạp cả ảnh vào RAM."""
    for hang in range(0, cao, canh):
        for cot in range(0, rong, canh):
            yield Window(cot, hang, min(canh, rong - cot), min(canh, cao - hang))


def kenh_rgb(anh):
    """Vị trí 3 kênh R, G, B (đếm từ 1). Ưu tiên khai báo trong file."""
    y_nghia = list(anh.colorinterp)
    can = [ColorInterp.red, ColorInterp.green, ColorInterp.blue]
    if all(k in y_nghia for k in can):
        return [y_nghia.index(k) + 1 for k in can]
    if anh.count >= 3:
        print("CẢNH BÁO: file không khai báo kênh màu, tạm coi kênh 1-2-3 là R-G-B.")
        return [1, 2, 3]
    raise SystemExit(f"Ảnh chỉ có {anh.count} kênh, cần đủ R, G, B.")


def mat_na(anh, **kw):
    """True ở pixel có dữ liệu, dù file dùng alpha, mask trong hay nodata."""
    return anh.dataset_mask(**kw) > 0


def la_luoi_met(crs):
    """CRS dùng để tính m² được: hệ chiếu đơn vị mét và không phải Web Mercator."""
    return bool(crs and crs.is_projected and crs.to_epsg() != 3857
                and math.isclose(crs.linear_units_factor[1], 1.0))


def dien_tich_pixel(transform):
    """|định thức| của affine: đúng cả khi ảnh bị xoay, không chỉ khi lưới thẳng."""
    return abs(transform.a * transform.e - transform.b * transform.d)


def utm_cua(lon, lat):
    """Múi UTM (WGS84) chứa điểm, suy từ kinh độ chứ không ghi cứng."""
    mui = min(60, int((lon + 180) // 6) + 1)
    return f"EPSG:{(32600 if lat >= 0 else 32700) + mui}"


def tinh_vari(r, g, b, mau_toi_thieu=1):
    """VARI = (G - R) / (G + R - B), cắt về [-1, 1]. |mẫu số| quá nhỏ thì cho VARI = 0."""
    r, g, b = (np.asarray(k, dtype="float32") for k in (r, g, b))
    mau = g + r - b
    gan_0 = np.abs(mau) < mau_toi_thieu
    vari = (g - r) / np.where(gan_0, 1, mau)
    return np.clip(np.where(gan_0, 0, vari), -1, 1).astype("float32")


def mo_anh_lam_viec():
    """Ảnh gốc hoặc bản đổi sang lưới mét (tao_cog.py tạo). Trả về (dataset, thông tin nguồn)."""
    duong_dan, muc = lay_lop("lam_viec")
    nguon = doc_json(DATA / muc["thong_tin"])["nguon"]
    anh = rasterio.open(duong_dan)
    if not la_luoi_met(anh.crs):
        raise SystemExit(f"{duong_dan.name} có CRS {anh.crs}, không dùng để tính m² được.")
    return anh, nguon


def ghi_cog(tam, ra, **kieu):
    """Chuyển GeoTIFF tạm thành COG (chia ô, có sẵn các mức thu nhỏ) rồi xóa file tạm."""
    from rasterio.shutil import copy
    copy(tam, ra, driver="COG", compress="DEFLATE", num_threads="ALL_CPUS", **kieu)
    Path(tam).unlink()


# ---------- Trạng thái các lớp cho web ----------

def kiem_lop():
    """Từng lớp trong hien_hanh.json có dùng được không, và có cùng sinh ra từ một ảnh gốc không."""
    hh, kq = doc_hien_hanh(), {}
    goc = hh.get("anh")
    for ten, muc in hh.items():
        loi, f = "", DATA / muc["file"]
        can = [f] + [DATA / muc[k] for k in ("thong_tin", "thong_ke") if k in muc]
        if thieu := [p.name for p in can if not p.exists()]:
            loi = f"Mất file {', '.join(thieu)}"
        elif goc and muc["nguon_sha256"] != goc["nguon_sha256"]:
            loi = "Lớp này tạo từ ảnh trực giao khác, cần chạy lại"
        elif f.suffix == ".tif" and ten in ("vari", "phan_loai") and "lam_viec" in hh:
            with rasterio.open(f) as a, rasterio.open(DATA / hh["lam_viec"]["file"]) as b:
                if (a.crs, a.shape) != (b.crs, b.shape) or not a.transform.almost_equals(b.transform):
                    loi = "Lưới ảnh không khớp ảnh làm việc"
        kq[ten] = {**muc, "loi": loi}
    return kq
