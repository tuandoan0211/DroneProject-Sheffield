// Bản đồ Sheffield. Mọi đường dẫn, tọa độ và số liệu đều lấy từ /api/trang-thai, không ghi cứng ở đây.
const $ = id => document.getElementById(id);
const so = (v, le = 0) => v.toLocaleString("vi-VN", { minimumFractionDigits: le, maximumFractionDigits: le });
const an = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const CHU_KY = 8000; // ms giữa hai lần hỏi lại các nguồn

const TEN_LOP = { vehicle: "Xe", building: "Nhà" };
const MAU_LOP = { vehicle: "#ffb020", building: "#ff5a6a" };
const MAU_THEM = ["#4cc9f0", "#c77dff", "#f1fa8c"];
const MAU_PHAN_LOAI = { 1: "#2e9e4f", 2: "#d9902f", 3: "#7d8aa5" }; // 0 = ngoài ảnh, để trong suốt

const map = L.map("map", { maxZoom: 23, zoomSnap: .25, zoomControl: false }).setView([0, 0], 2);
L.control.zoom({position:"topright",zoomInTitle:"Phóng to",zoomOutTitle:"Thu nhỏ"}).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

// Mỗi lớp một "pane" có thứ tự cố định, nên bật tắt lộn xộn vẫn không đổi trên dưới
[["nen", 200], ["anh", 210], ["pho", 220], ["khung", 410], ["khubay", 420]].forEach(([ten, z]) => {
  map.createPane(ten).style.zIndex = z;
});

// ---------- Trạng thái từng nguồn, mỗi nguồn báo lỗi riêng ----------
const NGUON = {
  may_chu: "Máy chủ web", osm: "Nền OpenStreetMap", titiler: "TiTiler (cắt ô ảnh)",
  yolo: "Khung nhận diện", dien_tich: "Bảng diện tích"
};
const trangThai = {};
let cheDo = "rgb", bangPhu = "";
function bao(ten, loai, chu) { // loai: tot | loi | cho
  if (trangThai[ten]?.loai === loai && trangThai[ten]?.chu === chu) return;
  trangThai[ten] = { loai, chu };
  const loi = Object.keys(NGUON).filter(k => trangThai[k]?.loai === "loi");
  $("caiDat").classList.toggle("canh-bao", loi.length > 0);
  $("caiDat").title = loi.length ? "Lỗi " + loi.map(k => NGUON[k]).join(", ") : "Cài đặt và nguồn dữ liệu";
  $("caiDat").setAttribute("aria-label", $("caiDat").title);
  $("nguon").innerHTML = Object.entries(NGUON).map(([k, nhan]) => {
    const t = trangThai[k] || { loai: "", chu: "Đang kiểm tra" };
    return `<li class="${t.loai}" data-nguon="${k}"><i></i><div>${nhan}<span>${an(t.chu)}</span></div></li>`;
  }).join("");
}
Object.keys(NGUON).forEach(k => bao(k, "", "Đang kiểm tra"));

async function lay(url, kieu = "json") {
  const r = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(6000) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return kieu === "json" ? r.json() : r;
}

// ---------- Nền OSM ----------
// Chỉ giới hạn độ phân giải nền. Ảnh drone vẫn dùng mức zoom riêng.
const OSM = ["https://tile.openstreetmap.de/{z}/{x}/{y}.png", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"];
let osmSo = 0, osmHen = null, choLai = 1000;
const lopOsm = L.tileLayer(OSM[0], {
  pane: "nen", maxNativeZoom: 18, maxZoom: 23,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
});
function huyThuNen() {
  clearTimeout(osmHen);
  osmHen = null;
}
lopOsm.on("loading", () => {
  huyThuNen();
  bao("osm", "cho", "Đang tải nền…");
});
lopOsm.on("remove", () => {
  huyThuNen();
  choLai = 1000;
  bao("osm", "cho", "Đã tắt");
});
lopOsm.on("load", () => {
  if (!map.hasLayer(lopOsm)) return;
  const tiles = [...lopOsm.getContainer().querySelectorAll("img.leaflet-tile")]
    .filter(t => t.src.startsWith(OSM[osmSo].split("{")[0]) && t.complete);
  const ok = tiles.filter(t => t.naturalWidth > 0).length;
  if (ok) {
    choLai = 1000;
    if (ok === tiles.length) bao("osm", "tot", "Đang dùng " + new URL(OSM[osmSo]).hostname);
    else bao("osm", "cho", `Tải được ${ok}/${tiles.length} ô nền. Di chuyển bản đồ để tải thêm.`);
    return;
  }
  if (osmHen) return;
  bao("osm", "loi", "Không tải được nền. Đang thử máy chủ khác.");
  osmHen = setTimeout(() => {
    osmHen = null;
    osmSo = 1 - osmSo;
    lopOsm.setUrl(OSM[osmSo]);
  }, choLai);
  choLai = Math.min(60000, choLai * 2);
});

// ---------- Các lớp ảnh qua TiTiler ----------
const lop = {};         // anh | vari | phan_loai -> L.tileLayer
let api = null, boundsAnh = null, titilerSong = null;

function taoLopAnh(ten, muc, them, pane) {
  const url = `${api.titiler}/cog/tiles/WebMercatorQuad/{z}/{x}/{y}?url=${encodeURIComponent("file:///data/" + muc.file)}${them}`;
  if (lop[ten]?._url === url) return;
  if (lop[ten]) map.removeLayer(lop[ten]);
  // bounds: không xin ô nằm ngoài ảnh, để ô lỗi thật sự là lỗi
  lop[ten] = L.tileLayer(url, { pane, maxZoom: 23, bounds: boundsAnh, attribution: ten === "anh" ? "Ảnh drone: Sheffield Cross, ghép bằng WebODM" : "" });
  lop[ten].on("tileerror", kiemTiTiler);
}

let dangKiemTiTiler = false;
async function kiemTiTiler() {
  if (dangKiemTiTiler || !api) return;
  dangKiemTiTiler = true;
  try {
    await lay(`${api.titiler}/healthz`, "tho");
    const muc = api.lop.anh;
    if (!muc || muc.loi) bao("titiler", "cho", "Đang chạy, chờ ảnh trực giao");
    else {
      try {
        await lay(`${api.titiler}/cog/info?url=${encodeURIComponent("file:///data/" + muc.file)}`);
        bao("titiler", "tot", "Đang chạy");
      } catch { bao("titiler", "loi", "Đang chạy nhưng không đọc được ảnh. Kiểm thư mục đã gắn vào Docker."); }
    }
    if (titilerSong === false) Object.values(lop).forEach(l => l.redraw()); // vừa nối lại: tải lại ô bị lỗi
    titilerSong = true;
  } catch {
    titilerSong = false;
    bao("titiler", api.lop.anh ? "loi" : "cho", api.lop.anh ? "Mất kết nối, ảnh và lớp phân tích không tải được. Đang thử lại." : "Chưa chạy. Chưa cần khi chưa có ảnh trực giao.");
  }
  dangKiemTiTiler = false;
}

// ---------- Vị trí chụp và GCP (kết quả A1, có trước ảnh trực giao) ----------
let lopKhuBay = null;
function veKhuBay() {
  if (lopKhuBay || !api.khu_bay) return;
  const { anh, gcp, crs_gcp } = api.khu_bay;
  lopKhuBay = L.featureGroup([
    ...anh.map(([lat, lon, ten]) => L.circleMarker([lat, lon], { pane: "khubay", radius: 4, color: "#fff", weight: 1, fillColor: "#1769aa", fillOpacity: 1, pmIgnore: true }).bindTooltip(an(ten))),
    ...gcp.map(g => L.circleMarker([g.lat, g.lon], { pane: "khubay", radius: 7, color: "#fff", weight: 2, fillColor: "#c62828", fillOpacity: 1, pmIgnore: true })
      .bindTooltip(`<span class="tam-gcp">${an(g.ten)}</span>`, { permanent: true, direction: "right", pane: "khubay", className: "nhan-gcp" })
      .bindPopup(`<b>GCP ${an(g.ten)}</b><br>X ${so(g.x, 2)} · Y ${so(g.y, 2)} · Z ${so(g.z, 2)} m<br>${an(crs_gcp)}, đánh dấu trên ${g.so_anh} ảnh`))
  ]);
}

// ---------- Nhận diện ----------
let khung = [], lopKhung = null, fileKhung = null;
const lopBat = new Set(); // mặc định rỗng: YOLO tắt
const mauLop = {};
function veKhung() {
  if (lopKhung) map.removeLayer(lopKhung);
  const conf = $("conf").value / 100;
  const hien = HinhHoc.locKhung(khung, { lop: lopBat, conf });
  const gan = $("hienNhan").checked && map.getZoom() >= 20;
  const nhin = map.getBounds();
  lopKhung = L.geoJSON(hien, {
    pane: "khung", pmIgnore: true,
    style: f => ({ color: mauLop[f.properties.lop], weight: 2, fillOpacity: .08 }),
    onEachFeature: (f, l) => {
      const p = f.properties, ten = an(TEN_LOP[p.lop] || p.lop);
      const the = `<div class="the-khung"><b>${ten}</b><br>Tin cậy ${so(p.tin_cay * 100, 1)}%<br>Vĩ độ ${p.lat.toFixed(6)}, kinh độ ${p.lon.toFixed(6)}<br>Khung ${so(p.m2, 1)} m²<br>Ô ${an(p.o)} · ${an(p.id)}</div>`;
      l.bindPopup(the);
      if (gan && nhin.contains([p.lat, p.lon])) l.bindTooltip(`${ten} ${so(p.tin_cay * 100)}%`, { permanent: true, direction: "top", className: "nhan-khung" });
      else l.bindTooltip(the, { sticky: true });
    }
  }).addTo(map);
  demKhung();
}
function demKhung() {
  const theoKhung = $("theoKhung").checked, b = map.getBounds(), conf = $("conf").value / 100;
  const trong = { conf, khungNhin: theoKhung ? [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()] : null };
  const dem = l => HinhHoc.locKhung(khung, { ...trong, lop: new Set([l]) }).length;
  document.querySelectorAll("#cacLop b").forEach(e => { e.textContent = so(dem(e.dataset.lop)); });
  const tong = HinhHoc.locKhung(khung, { ...trong, lop: lopBat }).length;
  $("demKhung").textContent = `${so(tong)} khung đang bật · ${theoKhung ? "Trong khung nhìn" : "Toàn khu"} · Dự đoán`;
  $("ghiYolo").textContent = "Số khung chưa được kiểm chứng. " + (api?.lop.yolo?.model?.ho_so?.ghi_chu || "");
}
async function taiKhung() {
  const muc = api.lop.yolo;
  if (!muc) { $("coYolo").hidden = true; $("choYolo").hidden = false; return bao("yolo", "cho", "Chưa có, chờ ảnh trực giao và model"); }
  if (muc.loi) { anYolo(); return bao("yolo", "loi", muc.loi); }
  try {
    if (fileKhung === muc.file) await fetch(`/data/${muc.file}`, { method: "HEAD", cache: "no-store" }).then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); });
    else {
      khung = (await lay(`/data/${muc.file}`)).features;
      fileKhung = muc.file;
      lopBat.clear();
      const cac = [...new Set(khung.map(f => f.properties.lop))].sort();
      cac.forEach((l, i) => { mauLop[l] = MAU_LOP[l] || MAU_THEM[i % MAU_THEM.length]; });
      $("cacLop").innerHTML = cac.map(l => `<label class="dong"><input type="checkbox" data-lop="${an(l)}"><i class="o-mau" style="background:${mauLop[l]}"></i><span>${an(TEN_LOP[l] || l)}</span><b data-lop="${an(l)}"></b></label>`).join("");
      const thap = Math.round((muc.conf_toi_thieu || 0) * 100);
      $("conf").min = thap; $("conf").value = thap; $("conf").nextElementSibling.textContent = `${thap}%`;
      veKhung();
    }
    $("coYolo").hidden = false; $("choYolo").hidden = true;
    bao("yolo", "tot", `${so(khung.length)} khung`);
  } catch (e) { anYolo(); bao("yolo", "loi", `Không tải được khung (${e.message}). Đang thử lại.`); }
}
function anYolo() { // không để khung cũ nằm lại trên bản đồ khi nguồn đã hỏng
  fileKhung = null; khung = []; lopBat.clear();
  if (lopKhung) { map.removeLayer(lopKhung); lopKhung = null; }
  $("coYolo").hidden = true; $("choYolo").hidden = false; $("choYolo").textContent = "Dữ liệu nhận diện đang lỗi, xem mục Nguồn dữ liệu.";
}

// ---------- Bảng diện tích: hiện đúng số trong JSON, web không tự tính ----------
async function taiDienTich() {
  const muc = api.lop.phan_loai, o = $("bangDienTich");
  if (!muc) { o.innerHTML = ""; return bao("dien_tich", "cho", "Chưa có, chờ ảnh trực giao"); }
  try {
    if (muc.loi) throw new Error(muc.loi);
    const d = await lay(`/data/${muc.thong_ke}`);
    const dong = (mau, x) => `<tr><td>${mau ? `<i class="o-mau" style="background:${mau}"></i> ` : ""}${an(x.ten)}</td><td>${so(x.m2)}</td><td>${so(x.ha, 3)}</td><td>${so(x.phan_tram, 1)}</td></tr>`;
    const mo = o.querySelector("details")?.open;
    const tyLe = d.loai.map(x => `<i style="flex:${Number(x.phan_tram)};background:${MAU_PHAN_LOAI[x.ma]}"></i>`).join("");
    o.innerHTML = `<div class="ty-le" aria-hidden="true">${tyLe}</div><table><tr><th>Loại</th><th>m²</th><th>ha</th><th>%</th></tr>${d.loai.map(x => dong(MAU_PHAN_LOAI[x.ma], x)).join("")}${dong("", { ten: "Tổng", ...d.tong })}</table>` +
      `<p class="ghi">Diện tích đất là ước tính, dễ nhầm với cỏ khô.</p><details ${mo ? "open" : ""}><summary>Thông số phân loại</summary><p class="ghi">Ngưỡng VARI ${so(d.nguong_vari_dung, 3)} (${d.da_chon_nguong_tay ? "chọn tay" : "Otsu, chưa chọn tay"}).` +
      (d.tham_so?.exg ? ` Bổ sung cỏ nhạt với ExG ≥ ${Number(d.tham_so.exg)}. Cỏ khô và mái nâu dễ lẫn với đất.` : " Chỉ dựa vào màu.") +
      (d.tham_so?.ket_cau ? " Có xét độ biến thiên sáng trong ô 21 × 21 pixel." : "") + "</p></details>";
    bao("dien_tich", "tot", "Đã tải");
  } catch (e) { o.innerHTML = ""; bao("dien_tich", "loi", `Không tải được bảng diện tích (${e.message}). Đang thử lại.`); }
}

// ---------- Bật tắt lớp ----------
function dongBo() {
  const co = t => api?.lop[t] && !api.lop[t].loi;
  const bat = { anh: co("anh"), vari: cheDo === "vari" && co("vari"), phan_loai: cheDo === "phan_loai" && co("phan_loai") };
  Object.entries(lop).forEach(([t, l]) => bat[t] ? l.addTo(map) : map.removeLayer(l));
  $("lopOsm").checked ? lopOsm.addTo(map) : map.removeLayer(lopOsm);
  if (lopKhuBay) $("lopKhuBay").checked ? lopKhuBay.addTo(map) : map.removeLayer(lopKhuBay);
  lop.anh?.setOpacity($("domAnh").value / 100);
  [lop.vari, lop.phan_loai].forEach(l => l?.setOpacity($("domPho").value / 100));
  $("coVari").hidden = !bat.vari;
  $("bangDienTich").hidden = !bat.phan_loai;
  $("choPho").hidden = Boolean(bat.vari || bat.phan_loai);
  $("thangVari").hidden = !bat.vari;
  $("congCuPho").hidden = !(bat.vari || bat.phan_loai);
  $("thanhSoSanh").hidden = !($("soSanh").checked && (bat.vari || bat.phan_loai));
  catLop();
}
function catLop() { // cắt pane phân tích ở vị trí thanh kéo, bên trái thấy ảnh gốc
  const pane = map.getPane("pho"), thanh = $("thanhSoSanh");
  if (thanh.hidden) { pane.style.clip = ""; return; }
  const c = map.getSize(), x = c.x * thanh.querySelector("input").value / 100;
  thanh.querySelector("i").style.left = `${x}px`;
  const a = map.containerPointToLayerPoint([x, 0]), b = map.containerPointToLayerPoint([c.x, c.y]);
  pane.style.clip = `rect(${a.y}px, ${b.x}px, ${b.y}px, ${a.x}px)`;
}
map.on("move zoomend resize", catLop);
$("thanhSoSanh").querySelector("input").addEventListener("input", catLop);
["lopOsm", "lopKhuBay", "soSanh"].forEach(i => $(i).addEventListener("change", dongBo));
document.querySelectorAll(".truot input").forEach(e => e.addEventListener("input", () => {
  e.nextElementSibling.textContent = `${e.value}%`;
  if (e.id === "conf") veKhung(); else dongBo();
}));
$("cacLop").addEventListener("change", e => { e.target.checked ? lopBat.add(e.target.dataset.lop) : lopBat.delete(e.target.dataset.lop); veKhung(); });
$("hienNhan").addEventListener("change", veKhung);
$("theoKhung").addEventListener("change", demKhung);
map.on("moveend", () => { if (khung.length) veKhung(); });

// ---------- Vẽ, đo, nhập, xuất ----------
const vung = L.featureGroup().addTo(map);
map.pm.setLang("vi");
map.pm.addControls({ position: "topleft", drawMarker: false, drawCircle: false, drawCircleMarker: false, drawPolyline: false, drawText: false, cutPolygon: true, rotateMode: false });
map.pm.removeControls();
function doVung() {
  $("xoaHet").hidden = !vung.getLayers().length;
  const ds = vung.getLayers(), m2 = ds.reduce((t, l) => t + HinhHoc.dienTich(l.getLatLngs()), 0);
  $("ketQuaVe").textContent = ds.length ? `${ds.length} vùng, tổng ${so(m2, 2)} m² = ${so(m2 / 10000, 4)} ha (đã trừ lỗ).` : "Dùng công cụ ở góc trái bản đồ để vẽ và đo diện tích.";
}
function themVung(l) { vung.addLayer(l); l.on("pm:edit pm:dragend", doVung); }
map.on("pm:create", e => { themVung(e.layer); doVung(); });
map.on("pm:remove", e => { vung.removeLayer(e.layer); doVung(); });
map.on("pm:cut", e => { vung.removeLayer(e.originalLayer); if (e.layer.getLatLngs?.().length) themVung(e.layer); doVung(); });
$("xuat").onclick = () => {
  if (!vung.getLayers().length) return void ($("baoVe").textContent = "Chưa có vùng nào để xuất.");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(vung.toGeoJSON(8), null, 2)], { type: "application/geo+json" }));
  a.download = "vung_ve.geojson"; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  $("baoVe").textContent = `Đã xuất ${vung.getLayers().length} vùng.`;
};
$("nhap").onclick = () => $("fileNhap").click();
$("fileNhap").onchange = async e => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  try {
    const [tot, bo] = HinhHoc.docVung(JSON.parse(await f.text()));
    if (!tot.length) throw new Error("không có vùng nào");
    const moi = L.geoJSON(tot, { style: { color: "#3388ff" } }).getLayers();
    moi.forEach(themVung); doVung();
    map.fitBounds(L.featureGroup(moi).getBounds(), { maxZoom: 21 });
    $("baoVe").textContent = `Đã nhập ${tot.length} vùng${bo ? `, bỏ ${bo} mục không phải vùng hợp lệ` : ""}.`;
  } catch { $("baoVe").textContent = "File không phải GeoJSON có vùng hợp lệ, chưa nhập gì."; }
};
$("xoaHet").onclick = () => { if (vung.getLayers().length && confirm("Xóa mọi vùng đã vẽ?")) { vung.clearLayers(); doVung(); $("baoVe").textContent = "Đã xóa."; } };

// ---------- Hỏi lại các nguồn theo chu kỳ ----------
function veToanKhu() {
  if (boundsAnh) map.fitBounds(boundsAnh, {paddingTopLeft:[12,68],paddingBottomRight:[12,40]});
  else if (lopKhuBay) map.fitBounds(lopKhuBay.getBounds().pad(.15));
}
$("veToanKhu").onclick = veToanKhu;

function capNhatNut() {
  $("yolo").disabled = $("coYolo").hidden;
  for (const k of ["vari", "phan_loai"]) $(k).disabled = !api?.lop[k] || !!api.lop[k].loi;
  for (const b of $("cheDo").children) b.setAttribute("aria-pressed", b.id === cheDo);
  const id = {rgb:1, yolo:2, vari:3, phan_loai:3, doVe:4, caiDat:5}[bangPhu || cheDo];
  for (let i = 1; i <= 5; i++) $("t" + i).parentElement.hidden = i !== id;
  $("tenPho").textContent = cheDo === "vari" ? "Chỉ số VARI" : "Diện tích lớp phủ";
  for (const k of ["doVe", "caiDat"]) $(k).setAttribute("aria-pressed", bangPhu === k);
}
function doiBang(k) {
  if (bangPhu === "doVe" && k !== "doVe") {
    map.pm.disableDraw();
    map.pm.disableGlobalEditMode();
    map.pm.disableGlobalDragMode();
    map.pm.disableGlobalRemovalMode();
    map.pm.disableGlobalCutMode();
    map.pm.removeControls();
  }
  if (k === "doVe" && bangPhu !== k) map.pm.addControls();
  bangPhu = k;
  $("bang").scrollTop = 0;
  capNhatNut();
}
for (const k of ["doVe","caiDat"]) $(k).onclick = () => {
  if ($("bang").hidden) $("gon").click();
  doiBang(bangPhu === k ? "" : k);
};
$("cheDo").onclick = e => {
  const mode = e.target.closest("button")?.id;
  if (!mode) return;
  cheDo = mode;
  $("domAnh").value = 100;
  $("domAnh").nextElementSibling.textContent = "100%";
  $("lopKhuBay").checked = $("soSanh").checked = false;

  lopBat.clear();
  document.querySelectorAll("#cacLop input").forEach(c => {
    c.checked = mode === "yolo";
    if (c.checked) lopBat.add(c.dataset.lop);
  });
  dongBo(); veKhung(); doiBang("");
};
capNhatNut();
$("gon").onclick = () => {
  if (bangPhu) doiBang("");
  const hidden = $("bang").hidden = !$("bang").hidden;
  $("gon").textContent = hidden ? "Hiện bảng" : "Ẩn bảng";
  $("gon").setAttribute("aria-expanded", !hidden);
};
$("day").hidden = !document.fullscreenEnabled;
$("day").onclick = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
document.addEventListener("fullscreenchange", () => {
  $("day").title = document.fullscreenElement ? "Thoát toàn màn hình" : "Toàn màn hình";
  $("day").setAttribute("aria-label", $("day").title);
});
new ResizeObserver(() => map.invalidateSize()).observe($("map"));
function hienViTri(p) {
  $("toaDo").textContent = `${p.lat.toFixed(5)}°, ${p.lng.toFixed(5)}°`;
}
map.on("mousemove", e => hienViTri(e.latlng));
map.on("moveend mouseout", () => hienViTri(map.getCenter()));

let lanDau = true;
async function capNhat() {
  try { api = await lay("/api/trang-thai"); bao("may_chu", "tot", "Đang chạy"); }
  catch { bao("may_chu", "loi", "Mất kết nối với server.py. Dữ liệu đã tải vẫn hiện, đang thử lại."); if (api) await kiemTiTiler(); return; }
  $("dauThu").hidden = !api.du_lieu_thu;
  const a = api.lop.anh, truoc = String(boundsAnh?.toBBoxString());
  boundsAnh = a && !a.loi ? L.latLngBounds([a.bounds_gps[1], a.bounds_gps[0]], [a.bounds_gps[3], a.bounds_gps[2]]) : null;
  veKhuBay();
  if (boundsAnh) {
    taoLopAnh("anh", a, "", "anh");
    if (api.lop.vari && !api.lop.vari.loi) {
      const { p2, p98 } = api.lop.vari;
      taoLopAnh("vari", api.lop.vari, `&rescale=${p2},${p98}&colormap_name=viridis`, "pho");
      $("variThap").textContent = so(p2, 2); $("variCao").textContent = so(p98, 2);
    }
    if (api.lop.phan_loai && !api.lop.phan_loai.loi) taoLopAnh("phan_loai", api.lop.phan_loai, `&colormap=${encodeURIComponent(JSON.stringify(MAU_PHAN_LOAI))}`, "pho");
  }
  $("huongDan").hidden = Boolean(boundsAnh);
  $("huongDan").innerHTML = a?.loi ? `<h2>Ảnh trực giao đang lỗi</h2>${an(a.loi)}` : api.tiff
    ? `<h2>Đã có ${an(api.tiff)}, chưa xử lý</h2><ol><li>Chạy <code>python scripts/tao_cog.py</code></li><li>Trang này tự cập nhật khi xong</li></ol>`
    : `<h2>Chưa có ảnh trực giao</h2><ol><li>Ghép 172 ảnh và file GCP bằng WebODM, xem <code>docs/WEBODM.md</code></li><li>Lưu GeoTIFF vào <code>data/orthophoto/odm_orthophoto.tif</code></li><li>Chạy <code>python scripts/tao_cog.py</code></li></ol>`;
  $("ghiAnh").textContent = boundsAnh ? "" : "Chưa có ảnh drone để hiện.";
  if (lanDau && !boundsAnh && lopKhuBay) $("lopKhuBay").checked = true; // chưa có ảnh thì hiện vị trí chụp
  if (lanDau || String(boundsAnh?.toBBoxString()) !== truoc) veToanKhu();
  dongBo();
  lanDau = false;
  await Promise.all([kiemTiTiler(), taiKhung(), taiDienTich()]);
  capNhatNut();
}
(async function lap() { await capNhat().catch(e => console.error(e)); setTimeout(lap, CHU_KY); })();
