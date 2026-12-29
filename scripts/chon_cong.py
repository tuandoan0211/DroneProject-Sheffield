"""In hai cổng dùng được: web và TiTiler. start_webgis.bat gọi file này.

Trên Windows, Hyper-V/Docker có thể giữ riêng các dải cổng và đổi sau mỗi lần khởi động
(xem: netsh interface ipv4 show excludedportrange protocol=tcp). Vì vậy thử mở cổng thật
rồi mới dùng, thay vì tin vào một số cố định.
"""
import socket

from chung import cau_hinh


def mo_duoc(cong):
    with socket.socket() as s:
        try:
            s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
            s.bind(("127.0.0.1", cong))
            return True
        except OSError:
            return False


def chon(uu_tien, tranh=()):
    for cong in [uu_tien, *(uu_tien + 150 * i for i in range(1, 30))]:
        if cong not in tranh and mo_duoc(cong):
            return cong
    raise SystemExit(f"Không tìm được cổng trống gần {uu_tien}.")


if __name__ == "__main__":
    ch = cau_hinh()["web"]
    web = chon(ch["cong_web"])
    print(web, chon(ch["cong_titiler"], (web,)))
