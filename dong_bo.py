# -*- coding: utf-8 -*-
"""
Đồng bộ tin rao từ nguoivietraovat.com sang trang mới (gocraovatviet.com).

Mỗi lần chạy:
  1. Đọc trang danh sách từng mục trên trang cũ, lấy tin đăng trong N ngày gần nhất.
  2. Mở trang chi tiết từng tin: tiêu đề, mô tả đầy đủ, số điện thoại, hình.
  3. Gửi lên  POST <RAOVAT_URL>/api/import/ads  theo lô. Máy chủ tự tải hình
     sang Vercel Blob và cập nhật tin nếu đã có (không sinh tin trùng).
  4. Ghi nhớ tin nào đã gửi (trang_thai.json) để lần sau bỏ qua tin không đổi.

Cách chạy (đứng trong thư mục này):

  python dong_bo.py                    chạy hằng ngày: lấy tin hôm qua và hôm nay
  python dong_bo.py --days 5           lấy rộng hơn (vd. máy tắt mấy hôm)
  python dong_bo.py --dry-run          chỉ crawl và in ra, không gửi gì
  python dong_bo.py --cats 88,86       chỉ vài mục (cid bên trang cũ)
  python dong_bo.py --gui-lai          gửi lại cả tin không đổi
  python dong_bo.py --khong-hinh       không chuyển hình (chạy thử cho nhanh)
  python dong_bo.py --bo-gio-nghi      chạy cả trong giờ nghỉ

Giờ nghỉ: GIO_NGHI trong .env (mặc định 0-7 = 0h–7h sáng giờ California) thì
không đồng bộ; lượt đang rải tin mà chạm giờ nghỉ cũng dừng, lượt sau gửi tiếp.

Không bao giờ lấy tin đăng trước mốc TU_NGAY (mặc định 2026-12-04).

Cấu hình đặt trong tệp .env cạnh script (xem .env.example):
  RAOVAT_URL=https://gocraovatviet.com
  IMPORT_TOKEN=<trùng với IMPORT_TOKEN trên Vercel>
  TU_NGAY=2026-12-04
  GIO_NGHI=0-7
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html as H
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests


def hom_nay_my() -> dt.date:
    """Ngày hiện tại theo giờ California — trang cũ ghi ngày đăng theo giờ này.
    Không dùng ngày của máy chạy: máy ở Việt Nam đi trước California 15 tiếng."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo('America/Los_Angeles')).date()
    except Exception:
        # Thiếu dữ liệu múi giờ: lấy UTC-8 (giờ mùa đông), lệch tối đa 1 tiếng mùa hè
        return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=8)).date()

def gio_my() -> dt.datetime:
    """Giờ hiện tại theo California (để tính giờ nghỉ)."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo('America/Los_Angeles'))
    except Exception:
        return dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=8)


def doc_gio_nghi(s: str) -> tuple[int, int] | None:
    """'0-7' -> (0, 7): nghỉ từ 0h đến trước 7h giờ California. Rỗng/'tat' = không nghỉ."""
    m = re.fullmatch(r'\s*(\d{1,2})\s*-\s*(\d{1,2})\s*', s or '')
    if not m:
        return None
    a, b = int(m.group(1)) % 24, int(m.group(2)) % 24
    return (a, b) if a != b else None


def dang_gio_nghi(nghi: tuple[int, int] | None) -> bool:
    if not nghi:
        return False
    h = gio_my().hour
    a, b = nghi
    return a <= h < b if a < b else (h >= a or h < b)


sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = Path(__file__).resolve().parent
NGUON = 'https://nguoivietraovat.com'
LIST_URL = (NGUON + '/Classified/Search.aspx?catId={cid}&City=&State=&Country=&PostalCode='
            '&AreaId=-1&Proximity=&Keywords=&KeywordsAll=N&CouponsOnly=N&pg={pg}')
DETAIL_BASE = NGUON + '/Classified/'
TRANG_THAI = HERE / 'trang_thai.json'
LOG_DIR = HERE / 'logs'
SELLER = 'Góc Rao Vặt Việt'
LO = 10                     # số tin mỗi lần gửi khi gửi ngay (máy chủ nhận tối đa 25)
LO_RAI = 4                   # số tin mỗi lô khi rải đều (lô nhỏ cho mượt)

# cid bên trang cũ -> mã mục con bên trang mới (server/src/lib/taxonomy.js)
CAT_MAP = {
    86: 'nha-thue', 87: 'apt-thue', 88: 'phong-thue', 90: 'nha-ban',
    91: 'oto', 92: 'sang-nhuong',
    93: 'viec-khac', 94: 'viec-nha', 95: 'viec-xuong', 96: 'viec-nail',
    97: 'viec-vp', 98: 'viec-nhahang', 99: 'viec-may', 117: 'viec-nha',
    100: 'dich-vu-khac', 101: 'du-lich', 102: 'bang-hieu', 103: 'sua-may',
    104: 'sua-xe', 105: 'sua-nha', 106: 'don-nha', 107: 'ong-nuoc',
    108: 'lam-vuon', 109: 'giat-tham', 110: 'day-kem', 111: 'dich-vu-khac',
    112: 'suc-khoe', 123: 'dam-bop', 122: 'dich-vu-khac',
    113: 'tu-vi', 114: 'linh-tinh', 115: 'loi-nguyen', 116: 'com-thang',
    118: 'ban-khac', 119: 'nhan-tin', 120: 'tim-nguoi', 121: 'linh-tinh',
    124: 'mien-phi',
}

# Dự phòng khi không gọi được /api/meta
CITIES_MAC_DINH = [
    'Westminster, CA', 'Garden Grove, CA', 'Santa Ana, CA', 'Anaheim, CA',
    'Fountain Valley, CA', 'Irvine, CA', 'Long Beach, CA', 'Los Angeles, CA',
    'San Diego, CA', 'San Jose, CA', 'Sacramento, CA', 'Oakland, CA',
    'Houston, TX', 'Dallas, TX', 'Arlington, TX', 'Austin, TX',
    'Atlanta, GA', 'Orlando, FL', 'Tampa, FL', 'Seattle, WA', 'Portland, OR',
    'Falls Church, VA', 'Arlington, VA', 'Philadelphia, PA', 'Boston, MA',
    'New Orleans, LA', 'Charlotte, NC', 'Denver, CO', 'Chicago, IL',
    'Phoenix, AZ', 'Minneapolis, MN', 'Toàn nước Mỹ',
]
# Tên gọi khác -> thành phố trong danh sách
BI_DANH = {'little saigon': 'Westminster, CA', 'bolsa': 'Westminster, CA',
           'huntington beach': 'Westminster, CA', 'hb': 'Westminster, CA', 'midway city': 'Westminster, CA',
           'phước lộc thọ': 'Westminster, CA', 'pl.thọ': 'Westminster, CA', 'stanton': 'Garden Grove, CA',
           'buena park': 'Anaheim, CA', 'bellflower': 'Long Beach, CA', 'mountain view': 'San Jose, CA',
           'milpitas': 'San Jose, CA', 'santa monica': 'Los Angeles, CA', 'downey': 'Los Angeles, CA',
           # đường lớn khu Little Saigon (Nam Cali): quy về Westminster như "Bolsa"
           'brookhurst': 'Westminster, CA', 'bushard': 'Westminster, CA',
           'newland': 'Westminster, CA', 'hazard': 'Westminster, CA', 'trask': 'Westminster, CA'}
# Viết tắt tên thành phố: xét TRƯỚC tên đầy đủ ("NHÀ G.G EUCLID/WESTMINSTER": Westminster ở đây là tên đường)
VIET_TAT = {r'g\.\s?g\.?': 'Garden Grove, CA'}

RE_PHONE = re.compile(r'(?<!\d)(?:\+?1[\s.\-–]?)?\(?([2-9]\d{2})\)?[\s.\-–]?(\d{3})[\s.\-–]?(\d{4})(?!\d)')
RE_PRICE = re.compile(r'\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?\s*(k\b)?\s*(/\s*(?:mo|month|tháng|th|wk|week|tuần|day|ngày|hr|hour|giờ)\b)?', re.I)
DON_VI = {'mo': '/tháng', 'month': '/tháng', 'tháng': '/tháng', 'th': '/tháng',
          'wk': '/tuần', 'week': '/tuần', 'tuần': '/tuần',
          'day': '/ngày', 'ngày': '/ngày', 'hr': '/giờ', 'hour': '/giờ', 'giờ': '/giờ'}


# --------------------------------------------------------------------------- #
# Tiện ích
# --------------------------------------------------------------------------- #
def doc_env(path: Path) -> None:
    """Nạp tệp .env đơn giản (KEY=VALUE), không ghi đè biến đã có."""
    if not path.exists():
        return
    for dong in path.read_text(encoding='utf-8-sig').splitlines():
        dong = dong.strip()
        if not dong or dong.startswith('#') or '=' not in dong:
            continue
        k, v = dong.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def thanh_chu(s: str) -> str:
    """HTML -> chữ thường, giữ xuống dòng."""
    s = re.sub(r'(?i)<br\s*/?>|</p>|</div>|</li>', '\n', s)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = H.unescape(s).replace('\xa0', ' ')
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r' *\n *', '\n', s)
    return re.sub(r'\n{3,}', '\n\n', s).strip()


def cat_tieu_de(s: str, toi_da: int = 118) -> str:
    s = re.sub(r'\s+', ' ', s).replace('**', '').strip()
    # Rác đầu tiêu đề: "*15 NĂM", "48 – 2007 TOYOTA", "11-30-2026 – CẦN THỢ"
    s = re.sub(r'^(?:[^\w$]+|(?:\d{1,3}|\d{1,2}[-/.]\d{1,2}(?:[-/.]\d{2,4})?)\s*[–—-]\s+)+', '', s)
    if len(s) <= toi_da:
        return s
    cut = s[:toi_da]
    i = cut.rfind(' ')
    return (cut[:i] if i > toi_da * 0.6 else cut).rstrip(' ,.;:–-') + '…'


def tim_so_dien_thoai(*doan: str) -> str | None:
    for d in doan:
        m = RE_PHONE.search(d or '')
        if m:
            a, b, c = m.groups()
            return f'({a}) {b}-{c}'
    return None


def tim_gia(*doan: str) -> tuple[int | None, str]:
    """Giá đầu tiên có dấu $ trong tiêu đề/mô tả. Không chắc thì trả None (thoả thuận)."""
    for d in doan:
        m = RE_PRICE.search(d or '')
        if not m:
            continue
        # "$1,800 - $2,000" là khoảng giá: không chọn bừa một đầu, để thoả thuận.
        sau = (d or '')[m.end():m.end() + 6]
        if re.match(r'\s*[-–~]\s*\$?\d', sau):
            return None, ''
        n = int(m.group(1).replace(',', ''))
        if m.group(2):
            n *= 1000
        if n <= 0 or n > 100_000_000:
            return None, ''
        don_vi = ''
        if m.group(3):
            k = re.sub(r'[/\s]', '', m.group(3)).lower()
            don_vi = DON_VI.get(k, '')
        return n, don_vi
    return None, ''


def doan_thanh_pho(text: str, cities: list[str]) -> str:
    t = text or ''
    tl = t.lower()
    ten = sorted(((c.split(',')[0].strip(), c) for c in cities if ',' in c), key=lambda x: -len(x[0]))
    for k, v in VIET_TAT.items():
        if re.search(rf'(?<!\w){k}(?!\w)', tl) and v in cities:
            return v
    for ngan, day_du in ten:
        if re.search(rf'(?<!\w){re.escape(ngan)}(?!\w)', t, re.I):
            return day_du
    for k, v in BI_DANH.items():
        if re.search(rf'(?<!\w){re.escape(k)}(?!\w)', tl) and v in cities:
            return v
    return ''          # không rõ ở đâu: để trống (web cho tin nhập về để trống), không gán "Toàn nước Mỹ"


# --------------------------------------------------------------------------- #
# Crawl trang cũ
# --------------------------------------------------------------------------- #
S = requests.Session()
S.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) raovat-dong-bo/1.0'})


# Đường dự phòng: gọi thẳng IP máy chủ gốc (nằm sau Cloudflare), kèm header
# Host. Dùng khi tên miền không vào được (Cloudflare chặn máy chủ GitHub, DNS
# lỗi…). Phải đi HTTP thường: máy chủ gốc cắt ngang bắt tay HTTPS của Python.
NGUON_IP = os.environ.get('NGUON_IP', '104.239.175.98').strip()
QUA_IP = {'bat': os.environ.get('QUA_IP', '') == '1', 'loi_ten_mien': 0}


def _get(url: str, qua_ip: bool) -> requests.Response:
    if qua_ip and NGUON_IP:
        return S.get(url.replace(NGUON, f'http://{NGUON_IP}', 1), timeout=45,
                     headers={'Host': 'nguoivietraovat.com'}, allow_redirects=False)
    return S.get(url, timeout=45)


def tai(url: str, lan: int = 3) -> str | None:
    for i in range(lan):
        qua_ip = QUA_IP['bat']
        try:
            r = _get(url, qua_ip)
            if r.status_code == 200 and 'nguoivietraovat' in r.text[:20000].lower():
                r.encoding = 'utf-8'
                return r.text
            if r.status_code == 404:
                return None
            loi = f'HTTP {r.status_code}'
        except requests.RequestException as e:
            loi = type(e).__name__
        # Tên miền hỏng liên tiếp vài lần thì chuyển hẳn sang IP gốc cho cả lượt chạy.
        if not qua_ip and NGUON_IP:
            QUA_IP['loi_ten_mien'] += 1
            if QUA_IP['loi_ten_mien'] >= 3 and not QUA_IP['bat']:
                QUA_IP['bat'] = True
                print(f'  ! tên miền lỗi ({loi}), chuyển sang IP gốc {NGUON_IP}', flush=True)
            if QUA_IP['bat']:
                return tai(url, lan)      # thử lại ngay, lần này qua IP
        time.sleep(2 * (i + 1))
    return None


def doc_trang_danh_sach(page: str, cid: int) -> list[dict]:
    out = []
    for blk in re.split(r'<table id="[^"]*_Listings_Table"', page)[1:]:
        blk = blk.split('</table>')[0]
        mt = re.search(r'HL_Title"\s+href="([^"]+)"\s*>(.*?)</a>', blk, re.S)
        md = re.search(r'DTRunLabel[^>]*>\s*\[(\d+)/(\d+)/(\d{4})\]', blk)
        if not mt or not md:
            continue
        lid = re.search(r'listing-(\d+)\.aspx', mt.group(1))
        if not lid:
            continue
        mo, d, y = (int(x) for x in md.groups())
        out.append({
            'cid': cid,
            'listing_id': lid.group(1),
            'ngay_dang': dt.date(y, mo, d),
            'tieu_de_ngan': thanh_chu(mt.group(2)),
            'url': DETAIL_BASE + mt.group(1).lstrip('./'),
        })
    return out


def quet_muc(cid: int, cutoff: dt.date, max_pages: int, da_co: set[str]) -> list[dict]:
    """Quét trang danh sách một mục. Dừng khi hết tin trong khoảng ngày, hoặc
    khi cả trang toàn tin đã xử lý (da_co) — tin mới luôn nằm ở các trang đầu."""
    tin = []
    for pg in range(1, max_pages + 1):
        page = tai(LIST_URL.format(cid=cid, pg=pg))
        if page is None:
            print(f'  ! cid {cid} trang {pg}: không tải được', flush=True)
            break
        rows = doc_trang_danh_sach(page, cid)
        moi = [r for r in rows if r['ngay_dang'] >= cutoff]
        tin.extend(moi)
        # Hết tin trong khoảng ngày (tin nổi bật cũ có thể lặp ở mọi trang, không tính)
        if not moi or all(r['listing_id'] in da_co for r in moi):
            break
        if f'pg={pg + 1}' not in page:
            break
    return tin


def doc_chi_tiet(r: dict) -> dict | None:
    page = tai(r['url'])
    if page is None:
        return None
    lid = r['listing_id']

    mt = re.search(r'id="ctl01_PageContent_Label_Title"[^>]*>(.*?)</span>', page, re.S)
    tieu_de = thanh_chu(mt.group(1)) if mt else r['tieu_de_ngan']

    mo_ta = ''
    i = page.find('id="ctl01_PageContent_TabC_Tab_Description"')
    if i >= 0:
        j = page.find('>', page.find('class="ajax__tab_panel"', i)) + 1
        k_candidates = [x for x in (page.find('<!---->', j), page.find('id="ctl01_PageContent_tbl_Main"', j)) if x > 0]
        k = min(k_candidates) if k_candidates else j + 8000
        mo_ta = thanh_chu(page[j:k])
    if not mo_ta:
        mm = re.search(r'id="ctl01_MetaDescription"[^>]*content="([^"]*)"', page)
        mo_ta = H.unescape(mm.group(1)).strip() if mm else ''

    mp = re.search(r'id="ctl01_PageContent_PhoneDiv"[^>]*>(.*?)</div>', page, re.S)
    phone_div = thanh_chu(mp.group(1)) if mp else ''

    hinh = []
    for src in re.findall(rf'["\'](/?(?:https?://(?:www\.)?nguoivietraovat\.com)?/Upload/\d+/{lid}/[^"\']+?\.(?:jpe?g|png|webp))["\']', page, re.I):
        if '/tn/' in src.lower():
            continue
        u = src if src.startswith('http') else NGUON + ('' if src.startswith('/') else '/') + src
        if u not in hinh:
            hinh.append(u)

    return {**r, 'tieu_de': tieu_de, 'mo_ta': mo_ta, 'phone_div': phone_div, 'hinh': hinh[:4]}


# --------------------------------------------------------------------------- #
# Chuyển sang định dạng trang mới
# --------------------------------------------------------------------------- #
def dung_tin(d: dict, cities: list[str]) -> tuple[dict | None, str]:
    cat = CAT_MAP.get(d['cid'])
    if not cat:
        return None, 'muc-chua-ho-tro'

    tieu_de = d['tieu_de'].strip()
    mo_ta = d['mo_ta'].replace('**', '').strip()

    phone = tim_so_dien_thoai(d['phone_div'], mo_ta, tieu_de)
    if not phone:
        return None, 'khong-co-so-dien-thoai'

    # Trang cũ tự cắt tiêu đề dài bằng "...": lấy lại tiêu đề từ đầu mô tả.
    if re.search(r'(\.\.\.|…)\s*$', tieu_de):
        goc = re.sub(r'(\.\.\.|…)\s*$', '', tieu_de).strip()
        dong_dau = mo_ta.split('\n')[0]
        if len(dong_dau) > len(goc):
            tieu_de = dong_dau

    # Tiêu đề trang cũ hay rất ngắn ("PHÒNG CHO THUÊ"): ghép thêm đầu mô tả.
    if len(tieu_de) < 12 or tieu_de.lower() in mo_ta.lower()[:len(tieu_de)] and len(tieu_de) < 25:
        dau = mo_ta
        if dau.lower().startswith(tieu_de.lower()):
            dau = dau[len(tieu_de):].lstrip(' .,:-–\n')
        tieu_de = f'{tieu_de} – {dau}' if tieu_de and dau else (tieu_de or dau)
    tieu_de = cat_tieu_de(tieu_de)
    if len(tieu_de) < 12:
        return None, 'tieu-de-qua-ngan'

    if len(mo_ta) < 30:
        mo_ta = f'{d["tieu_de"]}\n{mo_ta}'.strip()
    if len(mo_ta) < 30:
        mo_ta = f'{mo_ta}\nLiên lạc: {phone}'
    if len(mo_ta) < 30:
        return None, 'mo-ta-qua-ngan'

    gia, don_vi = tim_gia(d['tieu_de'], mo_ta)
    city = doan_thanh_pho(f'{d["tieu_de"]}\n{mo_ta}', cities)
    # 12h trưa giờ California (UTC-8) ngày đăng
    posted = dt.datetime(d['ngay_dang'].year, d['ngay_dang'].month, d['ngay_dang'].day, 20, tzinfo=dt.timezone.utc)

    return {
        'sourceId': d['listing_id'],
        'sourceUrl': d['url'],
        'cat': cat,
        'title': tieu_de,
        'priceMode': 'num' if gia else 'ask',
        'price': gia,
        'unit': don_vi,
        'city': city,
        'area': '',
        'descr': mo_ta[:3900],
        'seller': SELLER,
        'phone': phone,
        'postedAt': int(posted.timestamp() * 1000),
        'imageUrls': d['hinh'],
    }, ''


def dau_van_tay(t: dict) -> str:
    return hashlib.sha256(json.dumps(
        {k: t[k] for k in ('cat', 'title', 'price', 'unit', 'city', 'descr', 'phone', 'imageUrls')},
        ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


# --------------------------------------------------------------------------- #
# Chạy
# --------------------------------------------------------------------------- #
def main() -> int:
    doc_env(HERE / '.env')
    ap = argparse.ArgumentParser(description='Đồng bộ tin từ nguoivietraovat.com sang trang mới')
    ap.add_argument('--days', type=int, default=int(os.environ.get('SO_NGAY', 2)))
    ap.add_argument('--tu-ngay', default=os.environ.get('TU_NGAY', '2026-12-04'),
                    help='mốc ngày đầu tiên (YYYY-MM-DD), tin cũ hơn không lấy')
    ap.add_argument('--cats', default='', help='danh sách cid, cách nhau dấu phẩy')
    ap.add_argument('--max-pages', type=int, default=80)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--gui-lai', action='store_true')
    ap.add_argument('--khong-hinh', action='store_true')
    ap.add_argument('--quet-het', action='store_true',
                    help='quét hết các trang trong khoảng ngày, không dừng sớm khi gặp tin đã có')
    ap.add_argument('--qua-ip', action='store_true', help='gọi thẳng IP gốc ngay từ đầu')
    ap.add_argument('--rai-phut', type=int, default=int(os.environ.get('RAI_PHUT', 50)),
                    help='rải việc gửi đều trong bấy nhiêu phút tính từ lúc bắt đầu chạy '
                         '(0 = gửi ngay một lượt)')
    ap.add_argument('--lo', type=int, default=0, help='số tin mỗi lô (0 = tự chọn)')
    ap.add_argument('--bo-gio-nghi', action='store_true',
                    help='chạy cả trong giờ nghỉ (GIO_NGHI trong .env, mặc định 0-7 giờ California)')
    a = ap.parse_args()
    if a.qua_ip:
        QUA_IP['bat'] = True

    gio_nghi = None if a.bo_gio_nghi else doc_gio_nghi(os.environ.get('GIO_NGHI', '0-7'))
    if dang_gio_nghi(gio_nghi) and not a.dry_run:
        print(f'Giờ nghỉ ({gio_nghi[0]}h–{gio_nghi[1]}h giờ California, bây giờ {gio_my():%H:%M}): '
              f'không đồng bộ. Chạy tay bất chấp giờ nghỉ: python dong_bo.py --bo-gio-nghi')
        return 0

    base = os.environ.get('RAOVAT_URL', 'https://gocraovatviet.com').rstrip('/')
    token = os.environ.get('IMPORT_TOKEN', '').strip()
    if not a.dry_run and not token:
        print('Thiếu IMPORT_TOKEN. Tạo tệp .env cạnh script (xem .env.example).')
        return 2

    api = requests.Session()
    api.headers.update({'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})

    # Kiểm mã và lấy danh sách thành phố từ trang mới
    cities = CITIES_MAC_DINH
    try:
        meta = requests.get(f'{base}/api/meta', timeout=30).json()
        cities = meta.get('cities') or cities
    except Exception as e:
        print(f'(không lấy được /api/meta, dùng danh sách thành phố có sẵn: {e})')
    if not a.dry_run:
        r = api.get(f'{base}/api/import/ping', timeout=30)
        if r.status_code != 200:
            print(f'Máy chủ từ chối ({r.status_code}): {r.text[:200]}')
            print('Kiểm tra IMPORT_TOKEN trên Vercel đã đặt và đã triển khai lại chưa.')
            return 2

    tu_ngay = dt.date.fromisoformat(a.tu_ngay)
    hom_nay = hom_nay_my()
    cutoff = max(tu_ngay, hom_nay - dt.timedelta(days=max(1, a.days) - 1))
    cids = [int(x) for x in a.cats.split(',') if x.strip()] or list(CAT_MAP)
    print(f'Nguồn   : {NGUON}{f"  (qua IP gốc {NGUON_IP})" if QUA_IP["bat"] else ""}')
    print(f'Đích    : {base}{"  (XEM TRƯỚC, không gửi)" if a.dry_run else ""}')
    print(f'Khoảng  : {cutoff} .. {hom_nay} (giờ California), {len(cids)} mục\n')

    # Trạng thái lần trước: mã tin -> dấu vân tay (đã gửi) hoặc 'bo:<lý do>' (đã bỏ qua)
    trang_thai = {}
    if TRANG_THAI.exists():
        trang_thai = json.loads(TRANG_THAI.read_text(encoding='utf-8'))
    da_co = set() if a.gui_lai else set(trang_thai)

    # 1. Trang danh sách
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        dung_som = set() if a.quet_het else da_co
        ket = list(ex.map(lambda c: quet_muc(c, cutoff, a.max_pages, dung_som), cids))
    ds, thay, cu = [], set(), 0
    for cid, rows in zip(cids, ket):
        for r in rows:
            if r['listing_id'] in thay:
                continue
            thay.add(r['listing_id'])
            if r['listing_id'] in da_co:
                cu += 1               # đã xử lý lần trước: khỏi mở trang chi tiết
            else:
                ds.append(r)
        if rows:
            print(f'  cid {cid:>3} -> {CAT_MAP.get(cid, "?"):<14} {len(rows):4d} tin')
    print(f'\nTổng {len(thay)} tin trong khoảng ngày, {len(ds)} tin mới, '
          f'{cu} tin đã có ({time.time() - t0:.0f}s)')

    # 2. Trang chi tiết
    t0 = time.time()
    chi_tiet = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for i, x in enumerate(ex.map(doc_chi_tiet, ds), 1):
            chi_tiet.append(x)
            if i % 25 == 0 or i == len(ds):
                print(f'  đọc chi tiết {i}/{len(ds)}', flush=True)
    loi_tai = sum(1 for x in chi_tiet if x is None)
    print(f'Đọc chi tiết xong ({time.time() - t0:.0f}s), {loi_tai} tin không tải được')

    # 3. Dựng tin
    can_gui, bo = [], {}
    for d in chi_tiet:
        if d is None:
            continue
        t, ly_do = dung_tin(d, cities)
        if not t:
            bo[ly_do] = bo.get(ly_do, 0) + 1
            if not a.dry_run:
                trang_thai[d['listing_id']] = f'bo:{ly_do}'   # lần sau khỏi đọc lại
            continue
        t['_fp'] = dau_van_tay(t)
        if not a.gui_lai and trang_thai.get(t['sourceId']) == t['_fp']:
            bo['khong-doi'] = bo.get('khong-doi', 0) + 1
            continue
        can_gui.append(t)
    print(f'Cần gửi : {len(can_gui)} tin')
    for k, v in sorted(bo.items(), key=lambda x: -x[1]):
        print(f'  bỏ qua {v:4d}  {k}')

    LOG_DIR.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')

    if a.dry_run:
        out = LOG_DIR / f'xem-truoc-{stamp}.json'
        out.write_text(json.dumps(can_gui, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'\nĐã ghi bản xem trước: {out}')
        for t in can_gui[:3]:
            print(f'\n  [{t["cat"]}] {t["title"]}\n  {t["city"]} | {t["phone"]} | '
                  f'{"$" + format(t["price"], ",") + t["unit"] if t["price"] else "thoả thuận"} | {len(t["imageUrls"])} hình')
        return 0

    # 4. Gửi — rải đều trong khoảng RAI phút để tránh dồn tải, trông tự nhiên hơn
    dem = {'them': 0, 'cap-nhat': 0, 'bo-qua': 0, 'loi': 0}
    loi_chi_tiet = []
    q = '?khongHinh=1' if a.khong_hinh else ''
    rai_s = max(0, a.rai_phut) * 60
    lo = a.lo if a.lo > 0 else (LO_RAI if rai_s else LO)
    so_lo = (len(can_gui) + lo - 1) // lo
    # Mốc phải gửi xong = lúc bắt đầu chạy + RAI phút (đã trừ phần crawl đã tiêu).
    con_lai = max(0.0, (t0 + rai_s) - time.time()) if rai_s else 0.0
    nghi = (con_lai / so_lo) if (rai_s and so_lo > 1) else 0.0
    if nghi:
        print(f'Rải {len(can_gui)} tin thành {so_lo} lô (mỗi lô {lo}), '
              f'cách nhau ~{nghi / 60:.1f} phút, xong trong ~{con_lai / 60:.0f} phút.', flush=True)
    for idx, i in enumerate(range(0, len(can_gui), lo)):
        # Lượt chạy cuối ngày rải tin lấn sang giờ nghỉ: dừng, phần còn lại lượt sau gửi tiếp
        # (tin chưa gửi chưa ghi vào trang_thai.json nên lần sau vẫn được chọn).
        if idx and dang_gio_nghi(gio_nghi):
            print(f'  Tới giờ nghỉ ({gio_my():%H:%M} giờ California): dừng, còn '
                  f'{len(can_gui) - i} tin để lượt sau gửi.', flush=True)
            break
        batch = can_gui[i:i + lo]
        body = {'ads': [{k: v for k, v in t.items() if k != '_fp'} for t in batch]}
        for lan in range(3):
            try:
                r = api.post(f'{base}/api/import/ads{q}', json=body, timeout=120)
                if r.status_code == 200:
                    break
                print(f'  ! lô {idx + 1}: {r.status_code} {r.text[:200]}')
            except requests.RequestException as e:
                print(f'  ! lô {idx + 1}: {e}')
            time.sleep(5 * (lan + 1))
        else:
            dem['loi'] += len(batch)
            continue
        fp = {t['sourceId']: t['_fp'] for t in batch}
        for kq in r.json().get('ketQua', []):
            dem[kq['ketQua']] = dem.get(kq['ketQua'], 0) + 1
            if kq['ketQua'] in ('them', 'cap-nhat', 'bo-qua'):
                trang_thai[kq['sourceId']] = fp.get(kq['sourceId'])
            else:
                loi_chi_tiet.append(kq)
        print(f'  đã gửi {min(i + lo, len(can_gui))}/{len(can_gui)}', flush=True)
        TRANG_THAI.write_text(json.dumps(trang_thai, ensure_ascii=False), encoding='utf-8')
        # Nghỉ giữa các lô để rải đều (không nghỉ sau lô cuối).
        if nghi and idx < so_lo - 1:
            time.sleep(nghi)

    TRANG_THAI.write_text(json.dumps(trang_thai, ensure_ascii=False), encoding='utf-8')
    print(f'\nKết quả: thêm {dem["them"]}, cập nhật {dem["cap-nhat"]}, '
          f'bỏ qua {dem["bo-qua"]}, lỗi {dem["loi"]}')
    if loi_chi_tiet:
        out = LOG_DIR / f'loi-{stamp}.json'
        out.write_text(json.dumps(loi_chi_tiet, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'Chi tiết lỗi: {out}')
    return 1 if dem['loi'] else 0


if __name__ == '__main__':
    sys.exit(main())
