"""B4: chia ảnh thành thực vật / đất / khác rồi tính diện tích.

Chạy: python scripts/phan_loai.py --thu 0 0.03 0.06    (chỉ tạo ảnh so các ngưỡng để chọn bằng mắt)
      python scripts/phan_loai.py --nguong 0.03         (phân loại chính thức với ngưỡng đã chọn)
Ra:   data/analysis/<lần chạy>/PHANLOAI_cog.tif  0 ngoài ảnh, 1 thực vật, 2 đất, 3 khác
                               phanloai.json     ngưỡng, số pixel, m2, ha, %
                               so_sanh.jpg       ảnh gốc | Otsu | ngưỡng chọn tay
"""
import argparse

import cv2
import numpy as np
import rasterio
from rasterio.windows import Window

from chung import (cac_khoi, cau_hinh, dat_hien_hanh, dien_tich_pixel, ghi_cog, ghi_json, kenh_rgb, lan_chay,
                   mat_na, mo_anh_lam_viec, tinh_vari)

TEN = {1: "Thực vật", 2: "Đất", 3: "Khác"}
MAU = np.array([(0, 0, 0), (46, 158, 79), (217, 144, 47), (125, 138, 165)], "uint8")  # RGB


def otsu(tan_suat):
    """Ngưỡng Otsu từ histogram của VARI trên [-1, 1]: chọn chỗ tách làm phương sai giữa hai nhóm lớn nhất."""
    n = len(tan_suat)
    giua = (np.arange(n) + 0.5) * 2 / n - 1
    w0 = np.cumsum(tan_suat).astype(float)
    w1 = w0[-1] - w0
    tong = np.cumsum(tan_suat * giua)
    with np.errstate(divide="ignore", invalid="ignore"):
        phuong_sai = w0 * w1 * (tong / w0 - (tong[-1] - tong) / w1) ** 2
    return float((np.nanargmax(phuong_sai) + 1) * 2 / n - 1)  # mép phải của nhóm dưới


def lam_sach(m, r):
    """Opening xóa đốm lẻ, closing lấp lỗ nhỏ. r = bán kính tính bằng pixel."""
    if r < 1:
        return m
    o = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    m = cv2.morphologyEx(m.astype("uint8"), cv2.MORPH_OPEN, o)
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, o) == 1


def phan_loai(rgb, hop_le, nguong, ch, r, mau_toi_thieu=1):
    """rgb dạng (3, cao, rộng). Trả về mã 0-3."""
    do, luc, lam = rgb
    hsv = cv2.cvtColor(rgb.transpose(1, 2, 0), cv2.COLOR_RGB2HSV)
    # Mặt sân sơn xanh cũng có VARI cao. Đòi xanh lục mạnh nhất, Hue không ngả sang xanh lơ
    # và màu đủ đậm (S): trên ảnh Sheffield, sân sơn nhạt hơn hẳn cây cỏ.
    vari = tinh_vari(do, luc, lam, mau_toi_thieu)
    cay = ((vari > nguong) & (luc > do) & (luc > lam)
           & (hsv[..., 0] <= ch["hue_thuc_vat_toi_da"])
           & (hsv[..., 1] >= ch["sat_thuc_vat_toi_thieu"]) & hop_le)
    if ch.get("exg") is not None:
        # Cỏ vàng nhạt có thể có R >= G nhưng vẫn ít xanh lam.
        # Dùng số có dấu để tránh tràn khi nhân, trừ các kênh uint8.
        exg = 2 * luc.astype("int16") - do - lam
        # Chỉ mở rộng về vàng lục, tránh mặt sân tennis xanh lơ (H khoảng 46–52).
        co_nhat = (exg >= ch["exg"]) & (vari > -0.08) & (hsv[..., 0] <= 40)
        cay |= co_nhat & hop_le
    cay = lam_sach(cay, r) & hop_le
    dat = cv2.inRange(hsv, np.array(ch["hsv_dat_thap"]), np.array(ch["hsv_dat_cao"])) > 0
    dat = lam_sach(dat & ~cay & hop_le, r) & ~cay & hop_le
    if ch.get("ket_cau"):
        # Sheffield 5 cm/px. Cỏ khô có độ sáng biến thiên trong ô khoảng 1 m.
        v = hsv[..., 2].astype("float32")
        tb = cv2.blur(v, (21, 21))
        ps = cv2.blur(v*v, (21, 21)) - tb*tb
        du = cv2.erode(hop_le.astype("uint8"), np.ones((21, 21), "uint8"),
                       borderType=cv2.BORDER_CONSTANT, borderValue=0)
        co = (dat & (du > 0) & (ps >= 20**2) & (ps <= 40**2)
              & (tb >= 90) & (cv2.blur(hsv[..., 1], (21, 21)) >= 50))
        cay |= co
        dat &= ~co
    ma = np.full(hop_le.shape, 3, "uint8")  # không phải cây, không giống đất -> khác
    ma[dat], ma[cay], ma[~hop_le] = 2, 1, 0
    return ma


def khoi_co_le(anh, le, canh=1024):
    """Từng khối kèm phần lề xung quanh, để opening/closing ở mép khối ra đúng như làm cả ảnh."""
    for o in cac_khoi(anh.width, anh.height, canh):
        c0, h0 = max(0, o.col_off - le), max(0, o.row_off - le)
        c1 = min(anh.width, o.col_off + o.width + le)
        h1 = min(anh.height, o.row_off + o.height + le)
        trong = np.s_[o.row_off - h0:o.row_off - h0 + o.height, o.col_off - c0:o.col_off - c0 + o.width]
        yield o, Window(c0, h0, c1 - c0, h1 - h0), trong


def ghep_anh(cac_o, nhan):
    """Ghép các ảnh RGB cạnh nhau, có dòng chữ không dấu (OpenCV không vẽ được chữ có dấu)."""
    o = []
    for hinh, chu in zip(cac_o, nhan):
        hinh = cv2.copyMakeBorder(hinh, 34, 0, 0, 6, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        cv2.putText(hinh, chu, (6, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2, cv2.LINE_AA)
        o.append(hinh)
    return np.hstack(o)[:, :, ::-1]


def luu_jpg(p, bgr):
    cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tofile(p)  # chịu được đường dẫn có dấu


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nguong", type=float, help="ngưỡng VARI chọn tay (mặc định lấy trong cau_hinh.json)")
    ap.add_argument("--exg", type=int, choices=range(1, 511), metavar="1..510",
                    help="thêm nhánh ExG cho cỏ nhạt màu, dùng cùng --nguong")
    ap.add_argument("--thu", type=float, nargs="+", help="chỉ tạo ảnh so sánh các ngưỡng này")
    ap.add_argument("--lan", help="tên lần chạy (mặc định: thời gian)")
    ap.add_argument("--ket-cau", action="store_true", help="thử tách cỏ khô trên ảnh 5 cm/px")
    a = ap.parse_args()
    tat_ca = cau_hinh()
    ch, mtt = tat_ca["phan_loai"], tat_ca["vari"]["mau_toi_thieu"]
    if a.exg is not None:
        if a.nguong is None:
            ap.error("--exg cần --nguong để so với Otsu gốc")
        ch = dict(ch, exg=a.exg)
    ch_otsu = tat_ca["phan_loai"]
    anh, nguon = mo_anh_lam_viec()
    with anh:
        kenh, m2 = kenh_rgb(anh), dien_tich_pixel(anh.transform)
        if a.ket_cau:
            if a.exg is None or a.thu or abs(m2**0.5 - .05) > .005:
                ap.error("--ket-cau cần --exg và ảnh 5 cm/px ở độ phân giải gốc")
            ch = dict(ch, ket_cau=True)
        r = max(1, round(ch["ban_kinh_lam_sach_m"] / m2 ** 0.5))

        # Lượt 1: histogram VARI cả ảnh -> Otsu
        tan_suat = np.zeros(2000, "int64")
        for o in cac_khoi(anh.width, anh.height):
            hop_le = mat_na(anh, window=o)
            tan_suat += np.histogram(tinh_vari(*anh.read(kenh, window=o), mtt)[hop_le], 2000, (-1, 1))[0]
        tong = int(tan_suat.sum())
        if not tong:
            raise SystemExit("Ảnh không có pixel hợp lệ nào.")
        ng_otsu = otsu(tan_suat)
        ng_tay = a.nguong if a.nguong is not None else ch["nguong_vari_tay"]
        ra = lan_chay("analysis", a.lan)

        if a.thu:  # ảnh thu nhỏ để xem nhanh, không ra số diện tích
            k = max(1, max(anh.width, anh.height) / 1100)
            co = (round(anh.height / k), round(anh.width / k))
            nho = anh.read(kenh, out_shape=(3, *co))
            hl = mat_na(anh, out_shape=co)
            r_nho = max(1, round(r / k)) if r / k >= 0.5 else 0
            muc = [ng_otsu, *a.thu]
            hinh = [nho.transpose(1, 2, 0)] + [MAU[phan_loai(nho, hl, n, ch if i else ch_otsu, r_nho, mtt)]
                                               for i, n in enumerate(muc)]
            luu_jpg(ra / "thu_nguong.jpg", ghep_anh(hinh, ["anh goc", f"Otsu {ng_otsu:.3f}"] + [f"{n:g}" for n in a.thu]))
            print(f"Otsu = {ng_otsu:.4f}. Xem {ra / 'thu_nguong.jpg'} rồi chạy lại với --nguong.")
            return

        # Lượt 2: phân loại từng khối ở độ phân giải gốc
        dem = {"otsu": np.zeros(4, "int64"), "chon": np.zeros(4, "int64")}
        dung = ng_otsu if ng_tay is None else ng_tay
        buoc = max(1, -(-max(anh.width, anh.height) // 1100))  # bước lấy mẫu cho ảnh so sánh
        xem = np.zeros((3, -(-anh.height // buoc), -(-anh.width // buoc), 3), "uint8")
        kieu = dict(driver="GTiff", dtype="uint8", count=1, width=anh.width, height=anh.height, crs=anh.crs,
                    transform=anh.transform, nodata=0, tiled=True, blockxsize=512, blockysize=512, compress="deflate")
        with rasterio.open(ra / "tam.tif", "w", **kieu) as f:
            for o, rong_hon, trong in khoi_co_le(anh, max(10, 8 * r + 2)):
                rgb, hop_le = anh.read(kenh, window=rong_hon), mat_na(anh, window=rong_hon)
                ma = phan_loai(rgb, hop_le, dung, ch, r, mtt)[trong]
                ma_otsu = ma if ng_tay is None else phan_loai(rgb, hop_le, ng_otsu, ch_otsu, r, mtt)[trong]
                dem["chon"] += np.bincount(ma.ravel(), minlength=4)
                dem["otsu"] += np.bincount(ma_otsu.ravel(), minlength=4)
                f.write(ma, 1, window=o)
                dh, dc = -o.row_off % buoc, -o.col_off % buoc
                h, c = (o.row_off + dh) // buoc, (o.col_off + dc) // buoc
                for lop, hinh in enumerate([rgb.transpose(1, 2, 0)[trong], MAU[ma_otsu], MAU[ma]]):
                    manh = hinh[dh::buoc, dc::buoc]
                    xem[lop, h:h + manh.shape[0], c:c + manh.shape[1]] = manh
        crs = anh.crs.to_string()

    assert dem["chon"][1:].sum() == tong, "Ba lớp phải cộng lại đúng bằng số pixel hợp lệ"
    ghi_cog(ra / "tam.tif", ra / "PHANLOAI_cog.tif", overview_resampling="nearest")

    def dien_tich(n):
        n = int(n)
        return {"so_pixel": n, "m2": round(n * m2, 4), "ha": round(n * m2 / 10000, 6), "phan_tram": round(100 * n / tong, 4)}

    kq = {
        "nguon": nguon, "crs": crs, "m2_moi_pixel": m2,
        "nguong_vari_dung": dung, "nguong_otsu": round(ng_otsu, 4), "da_chon_nguong_tay": ng_tay is not None,
        "tham_so": {**{k: v for k, v in ch.items() if k != "ghi_chu"}, "ban_kinh_px": r},
        "tong": dien_tich(tong),
        "loai": [{"ma": i, "ten": t, **dien_tich(dem["chon"][i])} for i, t in TEN.items()],
        "neu_dung_otsu": [{"ma": i, "ten": t, **dien_tich(dem["otsu"][i])} for i, t in TEN.items()],
        "do_chinh_xac": "chưa kiểm mẫu, xem scripts/kiem_mau.py",
    }
    ghi_json(ra / "phanloai.json", kq)
    ten = f"VARI {dung:.3f}" + (f" + ExG >= {a.exg}" if a.exg else "")
    if a.ket_cau:
        ten += " + texture"
    luu_jpg(ra / "so_sanh.jpg", ghep_anh(xem, ["anh goc", f"Otsu {ng_otsu:.3f}", ten]))
    dat_hien_hanh("phan_loai", ra / "PHANLOAI_cog.tif", nguon, thong_ke=f"analysis/{ra.name}/phanloai.json")
    if ng_tay is None:
        print("CHÚ Ý: chưa có ngưỡng chọn tay nên đang dùng Otsu. Dùng --thu để so rồi --nguong để chốt.")
    for d in kq["loai"] + [{"ten": "Tổng", **kq["tong"]}]:
        print(f"{d['ten']:<9}{d['so_pixel']:>14,} px {d['m2']:>14,.2f} m2 {d['ha']:>9.4f} ha {d['phan_tram']:>7.2f} %")
    print("Đã ghi", ra)


if __name__ == "__main__":
    main()
