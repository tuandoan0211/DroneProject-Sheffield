// Hàm thuần, không đụng giao diện: kiểm được bằng "node --test tests/".
(function (goc) {
  const A = 6378137, F = 1 / 298.257223563, E2 = F * (2 - F); // elipxoit WGS84
  const RAD = Math.PI / 180;

  // Diện tích một vòng [{lat, lng}...]. Trải phẳng quanh vĩ độ giữa bằng hai bán kính cong
  // của elipxoit rồi dùng công thức dây giày. Đủ đúng cho vùng cỡ vài km.
  function dienTichVong(vong) {
    if (vong.length < 3) return 0;
    const lat0 = vong.reduce((t, p) => t + p.lat, 0) / vong.length, lng0 = vong[0].lng;
    const w = 1 - E2 * Math.sin(lat0 * RAD) ** 2;
    const kx = A / Math.sqrt(w) * Math.cos(lat0 * RAD) * RAD; // mét trên một độ kinh
    const ky = A * (1 - E2) / w ** 1.5 * RAD;                 // mét trên một độ vĩ
    let s = 0;
    vong.forEach((p, i) => {
      const q = vong[(i + 1) % vong.length];
      s += (p.lng - lng0) * (q.lat - lat0) - (q.lng - lng0) * (p.lat - lat0);
    });
    return Math.abs(s * kx * ky) / 2;
  }

  // Polygon của Leaflet là [vòng ngoài, lỗ 1, ...]; MultiPolygon là danh sách nhiều Polygon.
  function dienTich(latlngs) {
    const cacPhan = Array.isArray(latlngs[0]?.[0]) ? latlngs : [latlngs];
    return cacPhan.reduce((t, [ngoai, ...lo]) =>
      t + dienTichVong(ngoai || []) - lo.reduce((u, v) => u + dienTichVong(v), 0), 0);
  }

  // Lọc khung theo lớp đang bật, độ tin cậy, và (nếu có) khung nhìn [tây, nam, đông, bắc].
  function locKhung(features, { lop, conf, khungNhin }) {
    return features.filter(({ properties: p }) => lop.has(p.lop) && p.tin_cay >= conf &&
      (!khungNhin || (p.lon >= khungNhin[0] && p.lon <= khungNhin[2] && p.lat >= khungNhin[1] && p.lat <= khungNhin[3])));
  }

  // Chỉ giữ Polygon/MultiPolygon hợp lệ khi nhập file. Trả về [danh sách, số mục bị bỏ].
  function docVung(geojson) {
    const muc = geojson?.type === "FeatureCollection" ? geojson.features
      : geojson?.type === "Feature" ? [geojson]
      : geojson?.coordinates ? [{ type: "Feature", properties: {}, geometry: geojson }] : null;
    if (!Array.isArray(muc)) throw new Error("Không phải GeoJSON");
    const diemTot = d => Array.isArray(d) && Math.abs(d[0]) <= 180 && Math.abs(d[1]) <= 90;
    const vongTot = v => Array.isArray(v) && v.length >= 4 && v.every(diemTot);
    const daGiacTot = d => Array.isArray(d) && d.length > 0 && d.every(vongTot);
    const tot = muc.filter(f => {
      const g = f?.geometry;
      return g && ((g.type === "Polygon" && daGiacTot(g.coordinates)) ||
        (g.type === "MultiPolygon" && g.coordinates.length > 0 && g.coordinates.every(daGiacTot)));
    });
    return [tot, muc.length - tot.length];
  }

  const HinhHoc = { dienTichVong, dienTich, locKhung, docVung };
  if (typeof module !== "undefined") module.exports = HinhHoc; else goc.HinhHoc = HinhHoc;
})(this);
