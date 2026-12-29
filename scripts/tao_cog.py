"""B1 + B2: đọc thông số GeoTIFF của WebODM, rồi tạo COG hiển thị và ảnh làm việc theo mét.

Chạy: python scripts/tao_cog.py            (kiểm + tạo)
      python scripts/tao_cog.py --chi-kiem (chỉ kiểm, không tạo ảnh)
Vào:  data/orthophoto/odm_orthophoto.tif   (chỉ đọc)
Ra:   data/processed/<lần chạy>/thong_tin.json
                                 hien_thi_cog.tif   RGB + alpha, giữ CRS gốc, cho TiTiler
                                 lam_viec_cog.tif   chỉ có khi CRS gốc không phải lưới mét
"""
import argparse

import numpy as np
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform as doi_diem
from rasterio.warp import transform_bounds

from chung import (GOC, cac_khoi, cau_hinh, dat_hien_hanh, dien_tich_pixel, ghi_cog, ghi_json, kenh_rgb,
                   la_luoi_met, lan_chay, mat_na, thong_tin_nguon, tim_tiff, utm_cua)


def doc_thong_so(anh):
    """B1: những gì gdalinfo cho biết. Thiếu CRS thì dừng, không tự gán."""
    if anh.crs is None:
        raise SystemExit("TIFF không có CRS. Không tự gán, hãy xuất lại từ WebODM.")
    if anh.transform.is_identity:
        raise SystemExit("TIFF không có affine (không biết pixel nằm ở đâu trên mặt đất).")
    if any(k != "uint8" for k in anh.dtypes):
        raise SystemExit(f"Kiểu dữ liệu {anh.dtypes}, script chỉ nhận ảnh màu 8 bit.")
    ts = {
        "rong": anh.width, "cao": anh.height, "crs": anh.crs.to_string(), "don_vi": anh.crs.linear_units,
        "transform": list(anh.transform)[:6], "bounds": list(anh.bounds),
        "do_phan_giai": list(anh.res), "so_kenh": anh.count, "kieu": anh.dtypes[0],
        "y_nghia_kenh": [k.name for k in anh.colorinterp], "nodata": anh.nodata,
        "nguon_mask": [[c.name for c in k] for k in anh.mask_flag_enums],
        "muc_thu_nho": anh.overviews(1), "nen": anh.compression.value if anh.compression else None,
        "the": anh.tags(), "luoi_met": la_luoi_met(anh.crs),
    }
    ts["bounds_gps"] = list(transform_bounds(anh.crs, "EPSG:4326", *anh.bounds, densify_pts=21))
    ts["canh_bao"] = []
    if anh.count == 4 and ColorInterp.alpha not in anh.colorinterp:
        ts["canh_bao"].append("Kênh 4 không được khai báo là alpha nên không dùng làm mask. Kiểm lại vùng viền.")
    if all(c.name == "all_valid" for k in anh.mask_flag_enums for c in k):
        ts["canh_bao"].append("File không có alpha, mask hay nodata: mọi pixel bị coi là hợp lệ, kể cả viền đen.")
    return ts


def doi_chieu(anh):
    """Bao nhiêu tâm ảnh (EXIF) và GCP rơi vào vùng có dữ liệu của ảnh trực giao."""
    from kiem_dau_vao import doc_anh, doc_gcp
    ch = cau_hinh()["nguon"]
    thu_muc = GOC / ch["thu_muc_anh"]
    if not thu_muc.is_dir():
        return "không có ảnh nguồn để đối chiếu"

    def dem(crs, xy):
        x, y = doi_diem(crs, anh.crs, *zip(*xy))
        # Lấy mask tại từng điểm; điểm ngoài khung ảnh cho kết quả 0
        gia_tri = anh.sample(zip(x, y), masked=True)
        return {"trong_vung_co_du_lieu": sum(bool((~np.ma.getmaskarray(v)).any()) for v in gia_tri), "tong": len(xy)}

    gps = [(a["lon"], a["lat"]) for p in thu_muc.glob("*.JPG") if "lon" in (a := doc_anh(p))]
    crs_gcp, qs, _ = doc_gcp(thu_muc / ch["file_gcp"])
    return {"tam_anh_exif": dem("EPSG:4326", gps), "gcp": dem(crs_gcp.to_wkt(), sorted({q["xyz"][:2] for q in qs}))}


def ghi_rgba(anh, tam):
    """Chép RGB + mask thành RGB + alpha theo từng khối. Trả về số pixel hợp lệ."""
    kieu = dict(driver="GTiff", dtype="uint8", count=4, width=anh.width, height=anh.height, crs=anh.crs,
                transform=anh.transform, tiled=True, blockxsize=512, blockysize=512, compress="deflate",
                zlevel=1, bigtiff="if_safer")
    rgb, hop_le = kenh_rgb(anh), 0
    with rasterio.open(tam, "w", **kieu) as ra:
        ra.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha]
        for o in cac_khoi(anh.width, anh.height):
            m = mat_na(anh, window=o)
            du_lieu = anh.read(rgb, window=o)
            du_lieu[:, ~m] = 0
            ra.write(du_lieu, [1, 2, 3], window=o)
            ra.write(m.astype("uint8") * 255, 4, window=o)
            hop_le += int(m.sum())
    return hop_le


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lan", help="tên lần chạy (mặc định: thời gian)")
    ap.add_argument("--chi-kiem", action="store_true", help="chỉ in thông số, không tạo ảnh")
    ap.add_argument("--khong-doi-chieu", action="store_true", help="bỏ bước so với EXIF và GCP")
    a = ap.parse_args()

    tiff = tim_tiff()
    with rasterio.open(tiff) as anh:
        ts = doc_thong_so(anh)
        for k, v in ts.items():
            print(f"{k:>15}: {v}")
        ts["doi_chieu"] = "bỏ qua" if a.khong_doi_chieu else doi_chieu(anh)
        print("Đối chiếu EXIF và GCP:", ts["doi_chieu"])
        if a.chi_kiem:
            return

        nguon = thong_tin_nguon(tiff)
        ra = lan_chay("processed", a.lan)
        hien_thi = ra / "hien_thi_cog.tif"
        ts["pixel_hop_le"] = ghi_rgba(anh, ra / "tam.tif")
    ghi_cog(ra / "tam.tif", hien_thi, predictor="YES", overview_resampling="average")
    buoc = [{"viec": "chép RGB + mask thành RGBA rồi ghi COG", "crs": ts["crs"],
             "tuong_duong": "gdal_translate -of COG -co COMPRESS=DEFLATE -co PREDICTOR=YES "
                            "-co OVERVIEW_RESAMPLING=AVERAGE odm_orthophoto.tif hien_thi_cog.tif"}]

    lam_viec = hien_thi
    if not ts["luoi_met"]:  # CRS theo độ, feet hoặc Web Mercator: đổi sang UTM để đo mét
        t, d, p, b = ts["bounds_gps"]
        utm = utm_cua((t + p) / 2, (d + b) / 2)
        lam_viec = ra / "lam_viec_cog.tif"
        with rasterio.open(hien_thi) as nguon_rgba, \
                WarpedVRT(nguon_rgba, crs=utm, resampling=Resampling.bilinear) as vrt:
            ghi_rgba(vrt, ra / "tam.tif")
        ghi_cog(ra / "tam.tif", lam_viec, predictor="YES", overview_resampling="average")
        buoc.append({"viec": f"đổi {ts['crs']} sang {utm}, nội suy bilinear", "crs": utm,
                     "tuong_duong": f"gdalwarp -t_srs {utm} -r bilinear hien_thi_cog.tif lam_viec_cog.tif"})

    with rasterio.open(lam_viec) as anh:
        o_m2 = dien_tich_pixel(anh.transform)
        hop_le = sum(int(mat_na(anh, window=o).sum()) for o in cac_khoi(anh.width, anh.height))
        lv = {"file": lam_viec.name, "crs": anh.crs.to_string(), "rong": anh.width, "cao": anh.height,
              "do_phan_giai_m": list(anh.res), "m2_moi_pixel": o_m2, "pixel_hop_le": hop_le,
              "dien_tich_hop_le_m2": hop_le * o_m2}
    ghi_json(ra / "thong_tin.json", {
        "nguon": nguon, "thong_so_goc": ts, "lam_viec": lv, "cac_buoc": buoc,
        "ghi_chu": "Chạy bằng GDAL đi kèm rasterio; 'tuong_duong' là lệnh GDAL cho cùng thao tác, không phải lệnh đã gõ.",
        "phien_ban": {"rasterio": rasterio.__version__, "gdal": rasterio.__gdal_version__}})
    tt = f"processed/{ra.name}/thong_tin.json"
    dat_hien_hanh("anh", hien_thi, nguon, thong_tin=tt, bounds_gps=ts["bounds_gps"])
    dat_hien_hanh("lam_viec", lam_viec, nguon, thong_tin=tt)
    print(f"Ảnh làm việc {lv['crs']}, {lv['do_phan_giai_m'][0] * 100:.2f} cm/px, "
          f"{hop_le:,} pixel hợp lệ = {lv['dien_tich_hop_le_m2']:,.2f} m2")
    print("Đã ghi", ra)


if __name__ == "__main__":
    main()
