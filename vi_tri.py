"""Xác định thành phố / khu vực của tin rao vặt - KHÔNG ĐOÁN.

Quy tắc:
  * Chỉ gán thành phố khi tin GHI RÕ tên thành phố đó (kể cả viết tắt quen thuộc
    G.G = Garden Grove, F.V = Fountain Valley, hoặc gõ sai nhẹ "Westminter").
  * Không suy ra từ góc đường, vùng lân cận, mã ZIP, số điện thoại...
  * Tên thành phố dùng làm tên đường ("Westminster/Magnolia", "Garden Grove Blvd")
    hoặc chỉ khoảng cách ("cách Westminster 20 phút") thì không tính.
  * Tin nhắc từ 2 thành phố trở lên (dịch vụ nhiều nơi, rao nhiều căn nhà) -> để trống.
  * Không gán được thành phố: ghi vào ô khu vực đúng nơi tin viết (góc đường,
    thành phố không có trên web, "Little Saigon"...), không có thì để trống.
"""
import re

# Viết tắt / gõ sai -> tên chuẩn (chỉ những dạng chắc chắn là tên thành phố)
BIEN_THE = {
    'Garden Grove': [r'g\.\s?g\.?'],
    'Fountain Valley': [r'f\.\s?v\.?'],
    'Westminster': [r'westminter', r'wesminster', r'westmister'],
    'San Jose': [r'san jos[ée]'],
    'Los Angeles': [r'l\.a\.'],
}

DUONG = re.compile(r'\s*(?:st|street|ave|avenue|blvd|boulevard|dr|drive|rd|road|way|ln|lane|pkwy|parkway|cir|ct|pl|hwy|fwy|freeway)\b\.?', re.I)
# "đi Houston" (tuyến xe), "Cal State Long Beach" (tên trường): không phải nơi đăng tin
TUYEN = re.compile(r'(?:(?<!\w)(?:đi|về|tới|to)|cal state|university|csu)\s+$', re.I)
CACH = re.compile(r'(?<!\w)(?:cách|gần|tới|đến|từ|near|from)\s+(?:\w+\s+)?$', re.I)

# Đường lớn vùng Little Saigon / Nam Cali (để nhận ra "A/B" là góc đường)
TEN_DUONG = ('bolsa|brookhurst|bushard|newland|hazard|trask|magnolia|euclid|mcfadden|edinger|warner|westminster|'
             'garden grove|harbor|beach|first|1st|fairview|newhope|new hope|ward|chapman|katella|lampson|orangewood|'
             'slater|talbert|goldenwest|springdale|ball|gilbert|bristol|moran|jefferson|garfield|dale|lincoln|'
             'valley view|la palma|knott|crescent|heil|bishop|seventeenth|17th|westminster ave|standard|main|'
             'harbor blvd|haster|stanford|benton|larson|ellis|yorktown|adams|hamilton|atlanta|ward|cerritos|ball road|'
             'woodruff|artesia|story|white|tully|king|capitol|senter|alum rock|mcLaughlin|bellaire|beechnut|wilcrest|'
             'jackson|grant|redondo|pch|pacific coast hwy|anaheim|university|segerstrom|sunflower|dyer|greenville')
RE_GOC = re.compile(rf'(?<![\w/])((?:{TEN_DUONG})(?:\s+(?:st|ave|blvd))?)\s*(?:/|&|\+|và|and|vs\.?)\s*((?:{TEN_DUONG})(?:\s+(?:st|ave|blvd))?)(?![\w/])', re.I)

# Nơi KHÔNG có trong danh sách thành phố của web: chỉ ghi vào ô khu vực
NOI_KHAC = ['Huntington Beach', 'Midway City', 'Stanton', 'Buena Park', 'Cypress', 'Tustin', 'Costa Mesa',
            'Newport Beach', 'Lake Forest', 'Laguna Niguel', 'Laguna Hills', 'Laguna Beach', 'Mission Viejo',
            'San Clemente', 'Placentia', 'Fullerton', 'Brea', 'Yorba Linda', 'La Habra', 'La Mirada', 'La Palma',
            'Seal Beach', 'Los Alamitos', 'Lakewood', 'Cerritos', 'Artesia', 'Bellflower', 'Downey', 'Norwalk',
            'Whittier', 'El Monte', 'Rosemead', 'Alhambra', 'San Gabriel', 'Monterey Park', 'Gardena', 'Torrance',
            'Redondo Beach', 'Hermosa Beach', 'Manhattan Beach', 'Santa Monica', 'Culver City', 'Marina del Rey',
            'Burbank', 'Pasadena', 'Corona', 'Riverside', 'Ontario', 'Chino Hills', 'Chino', 'Fontana', 'Rancho Cucamonga',
            'Murrieta', 'Temecula', 'Beaumont', 'Palm Springs', 'Palm Desert', 'Indio', 'La Quinta', 'Escondido',
            'El Cajon', 'Chula Vista', 'Oceanside', 'Milpitas', 'Santa Clara', 'Sunnyvale', 'Mountain View', 'Fremont',
            'Newark', 'Campbell', 'Cupertino', 'Hayward', 'San Francisco', 'Elk Grove', 'Vacaville', 'Roseville',
            'Yuba City', 'Stockton', 'Modesto', 'Fresno', 'Renton', 'Kent', 'Tukwila', 'Burien', 'Federal Way',
            'Bellevue', 'Lynnwood', 'Everett', 'Kirkland', 'Issaquah', 'Redmond', 'Tacoma', 'Sugar Land', 'Katy',
            'Pearland', 'Missouri City', 'Garland', 'Richardson', 'Plano', 'Grand Prairie', 'Irving', 'Carrollton',
            'McKinney', 'Frisco', 'Las Vegas', 'Bakersfield', 'Lancaster', 'Palmdale', 'Victorville',
            'Hemet', 'Perris', 'Moreno Valley', 'San Bernardino', 'Pomona', 'Walnut', 'Diamond Bar', 'West Covina',
            'Norco', 'Upland', 'Santa Barbara', 'Ventura', 'Oxnard', 'Gilroy', 'Salinas', 'Merced', 'Ceres', 'Little Saigon', 'Phước Lộc Thọ', 'Orange County', 'Vùng Bay', 'Bay Area']

VUNG = {'Little Saigon', 'Phước Lộc Thọ', 'Orange County', 'Vùng Bay', 'Bay Area'}   # tên vùng, không phải thành phố


def _chu(s):
    return (s or '').lower()


def _bo_qua(text, i, j):
    """Lần nhắc tên ở [i:j] là tên đường hoặc chỉ khoảng cách -> không tính."""
    if DUONG.match(text, j):
        return True
    if re.match(r'\s*(?:/|&|\+|vs\b)', text[j:], re.I) or re.search(r'(?:/|&|\+|\bvs\.?)\s*$', text[:i], re.I):
        return True
    truoc = text[max(0, i - 20):i]
    if CACH.search(truoc) or TUYEN.search(truoc):
        return True
    return False


def thanh_pho_ghi_ro(text, cities):
    """Thành phố trong danh sách web mà tin ghi rõ; '' nếu không có hoặc có từ 2 nơi trở lên."""
    t = text or ''
    thay = set()
    for c in cities:
        if ',' not in c:
            continue
        ten = c.split(',')[0].strip()
        mau = [re.escape(ten)] + BIEN_THE.get(ten, [])
        for p in mau:
            for m in re.finditer(rf'(?<!\w){p}(?!\w)', t, re.I):
                if not _bo_qua(t, m.start(), m.end()):
                    thay.add(c)
    if len(thay) != 1:
        return ''
    # Tin còn nhắc thành phố/khu khác (không phải để chỉ khoảng cách): không chắc tin ở đâu -> để trống
    for ten in NOI_KHAC:
        if ten in VUNG:
            continue
        for m in re.finditer(rf'(?<!\w){re.escape(ten).replace(chr(92) + " ", "[\\s-]")}(?!\w)', t, re.I):
            if not DUONG.match(t, m.end()) and not CACH.search(t[max(0, m.start() - 20):m.start()]):
                return ''
    return thay.pop()


RE_TP_BANG = re.compile(r'\b([A-Z][a-z]+(?:\s[A-Z][a-z]+){0,2}),\s*(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b')
BO_TU = {'ship', 'call', 'text', 'license', 'lic', 'nail', 'nails', 'spa', 'salon', 'inc', 'llc', 'moving', 'all', 'state', 'hair', 'trade'}


def khu_vuc(text):
    """Nơi tin ghi (để đưa vào ô khu vực khi không gán được thành phố). '' nếu tin không ghi."""
    t = text or ''
    for m in RE_TP_BANG.finditer(t):                      # "Las Vegas, NV"
        if not BO_TU & set(m.group(1).lower().split()) and not _bo_qua(t, m.start(), m.end()):
            return f'{m.group(1)}, {m.group(2)}'
    tim = []
    for ten in NOI_KHAC:
        for m in re.finditer(rf'(?<!\w){re.escape(ten)}(?!\w)', t, re.I):
            if not DUONG.match(t, m.end()) and not CACH.search(t[max(0, m.start() - 20):m.start()]):
                tim.append((m.start(), ten))
                break
    if re.search(r'(?<!\w)hb(?!\w)', t, re.I) and not any(x[1] == 'Huntington Beach' for x in tim):
        tim.append((re.search(r'(?<!\w)hb(?!\w)', t, re.I).start(), 'Huntington Beach'))
    g = RE_GOC.search(t)
    goc = f'{g.group(1).strip().title()}/{g.group(2).strip().title()}' if g else ''
    noi = [ten for _, ten in sorted(tim)]
    if goc and noi:
        return f'{goc}, {noi[0]}'
    if goc:
        return goc
    return ', '.join(noi[:2])
