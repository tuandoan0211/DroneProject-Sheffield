"""B3: chỉ số thực vật VARI = (G - R) / (G + R - B) từ ảnh làm việc.

Chạy: python scripts/tinh_vari.py
Ra:   data/analysis/<lần chạy>/VARI_cog.tif (float32, nodata -9999) và vari.json
"""
import argparse

import numpy as np
import rasterio

from chung import (cac_khoi, cau_hinh, dat_hien_hanh, ghi_cog, ghi_json, kenh_rgb, lan_chay, mat_na,
                   mo_anh_lam_viec, tinh_vari)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lan", help="tên lần chạy (mặc định: thời gian)")
    a = ap.parse_args()
    ch = cau_hinh()["vari"]
    anh, nguon = mo_anh_lam_viec()
    ra = lan_chay("analysis", a.lan)
    tan_suat, so_pixel, gan_0 = np.zeros(2000, "int64"), 0, 0
    nho_nhat, lon_nhat = np.inf, -np.inf
    with anh:
        kieu = dict(driver="GTiff", dtype="float32", count=1, width=anh.width, height=anh.height, crs=anh.crs,
                    transform=anh.transform, nodata=ch["nodata"], tiled=True, blockxsize=512, blockysize=512,
                    compress="deflate", zlevel=1, bigtiff="if_safer")
        rgb = kenh_rgb(anh)
        with rasterio.open(ra / "tam.tif", "w", **kieu) as f:
            for o in cac_khoi(anh.width, anh.height):
                r, g, b = anh.read(rgb, window=o)
                hop_le = mat_na(anh, window=o)
                vari = tinh_vari(r, g, b, ch["mau_toi_thieu"])
                v = vari[hop_le]
                if v.size:
                    nho_nhat, lon_nhat = min(nho_nhat, float(v.min())), max(lon_nhat, float(v.max()))
                    tan_suat += np.histogram(v, bins=2000, range=(-1, 1))[0]
                    mau = g.astype(int) + r - b
                    gan_0 += int((np.abs(mau[hop_le]) < ch["mau_toi_thieu"]).sum())
                    so_pixel += v.size
                vari[~hop_le] = ch["nodata"]
                f.write(vari, 1, window=o)
    if not so_pixel:
        raise SystemExit("Ảnh không có pixel hợp lệ nào.")
    ghi_cog(ra / "tam.tif", ra / "VARI_cog.tif", predictor="YES", overview_resampling="average")

    # Thang màu trên web lấy khoảng 2%-98% để vài pixel cực trị không làm nhạt cả bản đồ
    cong_don = np.cumsum(tan_suat) / so_pixel
    p2, p98 = (float(np.searchsorted(cong_don, q) / 1000 - 1) for q in (0.02, 0.98))
    kq = {"nguon": nguon, "tham_so": ch, "min": nho_nhat, "max": lon_nhat, "p2": round(p2, 3), "p98": round(p98, 3),
          "pixel_hop_le": so_pixel, "pixel_mau_gan_0": gan_0}
    ghi_json(ra / "vari.json", kq)
    dat_hien_hanh("vari", ra / "VARI_cog.tif", nguon, p2=kq["p2"], p98=kq["p98"])
    print(f"VARI từ {nho_nhat:.4f} đến {lon_nhat:.4f}, {so_pixel:,} pixel hợp lệ, "
          f"{gan_0:,} pixel có mẫu số gần 0\nĐã ghi {ra}")


if __name__ == "__main__":
    main()
