#!/usr/bin/env python3
"""瓦データベースの別表を作り直す。

kawara.csv の元の列（id〜写真）はそのまま残し、最後の「付けた列」だけを計算し直す。
瓦師ID・報告書IDは、既にある kawarashi.csv / reports.csv の番号を引き継ぐ（番号は使い回さない）。
corrections.csv と places.csv は手で直す表なので、このスクリプトは書き換えない。

使い方: python3 scripts/kawara/build_tables.py [建造物目録の data.json]
"""
import csv, re, json, re, sys, os
from collections import defaultdict, OrderedDict

D = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'kawara')
KCSV = os.path.join(D, 'kawara.csv')
SCSV = os.path.join(D, 'kawarashi.csv')
RCSV = os.path.join(D, 'reports.csv')
MAPCSV = os.path.join(D, 'report_map.csv')
CHKCSV = os.path.join(D, 'checks.csv')
PAGECSV = os.path.join(D, 'pages.csv')
CORCSV = os.path.join(D, 'corrections.csv')
SAMECSV = os.path.join(D, 'same_tile.csv')
TODOCSV = os.path.join(D, 'to_check.csv')
KGCSV = os.path.join(D, 'keifu_groups.csv')
KFCSV = os.path.join(D, 'keifu.csv')
CATALOG = sys.argv[1] if len(sys.argv) > 1 else None

BASE = ['id','瓦師所在','B列','都道府県','現区画','役職','印','瓦師名','細工人など','その他銘記','銘記年号','西暦',
        '建造物','建物','報告書名','建造物所在','宗派など','銘記場所','棟梁','備考','記録者','写真']
ADDED = ['瓦師ID','報告書ID','銘の種類','確認の状態','確認すること','西暦年','瓦師所在の今の市町村','NDLのページ','出典の種類','同じ瓦の行']

def blank(s):
    t = (s or '').strip()
    return '' if t in ('＊', '*') else t

# ---- 名前の表記ゆれ（確かな物だけ同じ人にする）----
def norm_name(n):
    n = blank(n)
    if not n or set(n) <= set('□？?…・'):
        return ''
    n = re.sub(r'[\s　]+', '', n)
    n = re.sub(r'[（(][^）)]*[）)]', '', n)
    for a, b in [('ヱ','エ'),('ェ','エ'),('衞','衛'),('右エ門','右衛門'),('左エ門','左衛門'),('エ門','衛門')]:
        n = n.replace(a, b)
    n = re.sub(r'(製瓦場作|作之|造之|製|作|造)$', '', n)
    return n

# 報告書などの根拠で同じ人と分かった行（刻印のid → 代表の正規化名, 根拠）
# 名前だけで決めると別の時代の同姓の人まで混ざるので、行ごとに書く
SAME_PERSON_ROWS = {
    '174': ('横山源三郎', '相国寺本堂の報告書で「昭和十三修補・大佛横山」の刻印と「京ト大仏横山源三郎」の箆書が同じ修理（NDL 14092051 コマ39）'),
    '175': ('横山源三郎', '相国寺本堂の報告書で「昭和十三修補・大佛横山」の刻印と「京ト大仏横山源三郎」の箆書が同じ修理（NDL 14092051 コマ39）'),
}

GENERIC = {'左衛門','右衛門','兵衛','太郎','次郎','三郎','衛門','加賀','左エ門','作','製'}

def person_key(r):
    if r['id'] in SAME_PERSON_ROWS:
        return SAME_PERSON_ROWS[r['id']][0]
    return norm_name(r['瓦師名'])

def strip_title(n):
    n = re.sub(r'^(藤原朝臣|藤原|秦|平安城|大佛|大仏)', '', n)
    n = re.sub(r'^.{1,8}?[尉椽守](?=橘)', '', n)   # 谷口石見尉橘吉長 → 橘吉長
    return re.sub(r'^([橘源平])氏', r'\1', n)      # 橘氏義長 → 橘義長

GIVEN = r'(衛門|ヱ門|エ門|兵衛|郎|助|吉|蔵|作|治|七|八|之|輔|夫|門|介|平|次|松)$'
NOT_SURNAME = {'藤原','加賀','大佛','大仏','御用','南都','西京','京都'}

def surname_of(n):
    """苗字らしい所（頭の2字、橘は1字）。分からない時は空"""
    n = strip_title(n)
    if n.startswith('橘') and len(n) >= 3:
        return '橘'
    if len(n) >= 4 and re.search(GIVEN, n) and not re.search(r'[□＊ぁ-んァ-ン]', n[:2]) and n[:2] not in NOT_SURNAME:
        return n[:2]
    return ''

# ---- 銘の種類（本文の言葉から自動で分ける。迷う物は「不明」）----
def kind_of(r):
    t = ' '.join(blank(r[k]) for k in ('銘記場所','備考','その他銘記','役職'))
    ks = []
    if re.search('棟札', t): ks.append('棟札')
    if re.search('墨書', t): ks.append('墨書')
    if re.search('文書|下行帳|清算書|勘定書|記録板', t): ks.append('文書')
    if re.search('箆|ヘラ|へら', t): ks.append('箆書')
    if re.search('刻印|押印|印刻|印$|^印|の印|印。|スタンプ', t) or blank(r['備考']) in ('印','刻印'): ks.append('刻印')
    if re.search('陰刻|刻銘|刻み|と刻', t) and '刻印' not in ks: ks.append('刻銘')
    return '・'.join(OrderedDict.fromkeys(ks)) or '不明'

# ---- 今の市町村（現区画から）----
KYOTO_WARDS = {'東山区','伏見区','中京区','南区','右京区','西京区','上京区','北区','山科区','下京区','左京区'}
PREF_CITY = {'宇治市':'京都府宇治市','八幡市':'京都府八幡市','綾部市':'京都府綾部市','舞鶴市':'京都府舞鶴市',
             '向日市':'京都府向日市','相楽郡':'京都府相楽郡','加佐郡':'京都府加佐郡（今の舞鶴市・福知山市）',
             '滋賀県大津市':'滋賀県大津市','京都市':'京都府京都市'}
def city_of(r):
    k = blank(r['現区画'])
    if not k or k in ('不明','山城'):
        return ''
    if k in KYOTO_WARDS:
        return '京都府京都市' + k
    if k in PREF_CITY:
        return PREF_CITY[k]
    if k == '大阪府' and '谷川' in r['瓦師所在'] + r['備考'] or '岬町' in r['備考']:
        return '大阪府泉南郡岬町'
    return k  # 府県名だけの物はそのまま

ERAS = dict(x.split(':') for x in (
    '久安:1145 仁平:1151 久寿:1154 保元:1156 平治:1159 永暦:1160 応保:1161 長寛:1163 永万:1165 仁安:1166 嘉応:1169 承安:1171 '
    '安元:1175 治承:1177 養和:1181 寿永:1182 元暦:1184 文治:1185 建久:1190 正治:1199 建仁:1201 元久:1204 建永:1206 承元:1207 '
    '建暦:1211 建保:1213 承久:1219 貞応:1222 元仁:1224 嘉禄:1225 安貞:1227 寛喜:1229 貞永:1232 天福:1233 文暦:1234 嘉禎:1235 '
    '暦仁:1238 延応:1239 仁治:1240 寛元:1243 宝治:1247 建長:1249 康元:1256 正嘉:1257 正元:1259 文応:1260 弘長:1261 文永:1264 '
    '建治:1275 弘安:1278 正応:1288 永仁:1293 正安:1299 乾元:1302 嘉元:1303 徳治:1306 延慶:1308 応長:1311 正和:1312 文保:1317 '
    '元応:1319 元亨:1321 正中:1324 嘉暦:1326 元徳:1329 元弘:1331 正慶:1332 建武:1334 延元:1336 暦応:1338 興国:1340 康永:1342 '
    '貞和:1345 正平:1346 観応:1350 文和:1352 延文:1356 康安:1361 貞治:1362 応安:1368 永和:1375 康暦:1379 永徳:1381 至徳:1384 '
    '嘉慶:1387 康応:1389 明徳:1390 応永:1394 正長:1428 永享:1429 嘉吉:1441 文安:1444 宝徳:1449 享徳:1452 康正:1455 長禄:1457 '
    '寛正:1460 文正:1466 応仁:1467 文明:1469 長享:1487 延徳:1489 明応:1492 文亀:1501 永正:1504 大永:1521 享禄:1528 天文:1532 '
    '弘治:1555 永禄:1558 元亀:1570 天正:1573 文禄:1592 慶長:1596 元和:1615 寛永:1624 正保:1644 慶安:1648 承応:1652 明暦:1655 '
    '万治:1658 寛文:1661 延宝:1673 天和:1681 貞享:1684 元禄:1688 宝永:1704 正徳:1711 享保:1716 元文:1736 寛保:1741 延享:1744 '
    '寛延:1748 宝暦:1751 明和:1764 安永:1772 天明:1781 寛政:1789 享和:1801 文化:1804 文政:1818 天保:1830 弘化:1844 嘉永:1848 '
    '安政:1854 万延:1860 文久:1861 元治:1864 慶応:1865 明治:1868 大正:1912 昭和:1926 平成:1989 令和:2019').split())
OLDCH = str.maketrans({'萬': '万', '祿': '禄', '應': '応', '寳': '宝', '寶': '宝', '曆': '暦', '龜': '亀', '德': '徳', '壽': '寿',
                       '參': '参', '貳': '弐', '貮': '弐', '壹': '壱', '拾': '十', '廿': '二十', '卅': '三十'})
KNUM = {'元': 1, '一': 1, '壱': 1, '二': 2, '弐': 2, '三': 3, '参': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}

def knum(t):
    """漢数字（十・廿を含む）を数にする。読めなければ None"""
    if t.isdigit():
        return int(t)
    if '十' in t:
        a, _, b = t.partition('十')
        if any(c not in KNUM for c in a + b) or len(a) > 1 or len(b) > 1:
            return None
        return (KNUM[a] if a else 1) * 10 + (KNUM[b] if b else 0)
    return KNUM[t] if len(t) == 1 and t in KNUM else None

def wareki_year(t):
    """銘記年号の「元禄三年」「文明拾參年」「正徳2年」などから西暦年を出す（年の数字が読めない時は空）"""
    t = re.sub(r'[\s　]+', '', (t or '').translate(OLDCH))
    for era, y0 in ERAS.items():
        m = re.search(era + r'([0-9０-９]+|[元一二三四五六七八九十壱弐参]+)年', t)
        if m:
            n = knum(m.group(1).translate(str.maketrans('０１２３４５６７８９', '0123456789')))
            if n:
                return str(int(y0) + n - 1)
    return ''

def year_of(r):
    m = re.search(r'(\d{3,4})', blank(r['西暦']))
    if m:
        return m.group(1)
    return wareki_year(blank(r['銘記年号']))  # 西暦が空の時だけ、和暦から計算する

# ---- 報告書 ----
def tnorm(t):
    t = re.sub(r'[\s　]+', '', t or '')
    return t.replace('重文', '重要文化財').replace('報告所', '報告書').replace('國寶', '国宝').replace('萬', '万')

ALIAS = {'横梅院': '衡梅院'}

def match_catalog(cat, temple, bldg, title):
    """(資料, 照合のしかた) を返す。迷う物は資料なし。"""
    if not cat:
        return None, ''
    if title:
        tt = tnorm(re.split(r'[:：]', title)[0])
        core = re.sub(r'(修理工事報告書|修理工事報告|工事報告書|報告書)$', '', tt)
        cand = [x for x in cat if core and core in tnorm(x['title'] + x.get('subtitle', ''))]
        if len(cand) == 1:
            return cand[0], '自動（データの書名と一致）'
        if len(cand) > 1:
            dig = [x for x in cand if x.get('digital_url')]
            if len(dig) == 1:
                return dig[0], '自動（データの書名、デジタル化された版）要確認'
        return None, 'データの書名'
    if not temple:
        return None, ''
    names = {tnorm(temple), tnorm(ALIAS.get(temple, temple))}
    cand = [x for x in cat if any(n and n in tnorm(x['title']) for n in names)]
    toks = [t for t in re.split(r'[・、,（）()\s　附及并並び]+', bldg or '') if len(t) >= 2]
    if toks:
        scored = [(sum(tnorm(t) in tnorm(x['title'] + x.get('subtitle', '')) for t in toks), x) for x in cand]
        best = max((s for s, _ in scored), default=0)
        hit = [x for s, x in scored if s == best and s > 0]
        if not hit and len(cand) == 1:
            return cand[0], '自動（書名に建造物名だけ）要確認'
        cand = hit
    else:
        cand = []
    if len(cand) == 1:
        return cand[0], '自動（書名に建造物名と建物名）'
    if len(cand) > 1:
        dig = [x for x in cand if x.get('digital_url')]
        if len(dig) == 1:
            return dig[0], '自動（候補のうちデジタル化された版）要確認'
        return None, '候補が複数: ' + '／'.join(sorted({tnorm(x['title'])[:30] for x in cand}))[:150]
    return None, '未確定'

def pid_of(x):
    return (x.get('digital_url') or '').rsplit('/', 1)[-1] if x else ''

def koma_refs(text):
    """「14088720 コマ39・49」「NDL 13267605 コマ28,29」などから (資料番号, コマ) を取り出す"""
    out = []
    for m in re.finditer(r'(\d{6,9})\s*コマ\s*(\d{1,4}(?:\s*[・,、]\s*\d{1,4}(?!\d))*)', text or ''):
        for k in re.split(r'\s*[・,、]\s*', m.group(2)):
            out.append((m.group(1), k))
    return out


def _komas(r):
    out = []
    for x in str(r.get('NDLのページ') or '').split(';'):
        a = x.strip().split('/')
        if len(a) >= 2 and a[1].isdigit() and a[1] not in out:
            out.append(a[1])
    return out[:3]


def _todo_phrase(t):
    t = t.strip(' 、')
    t = re.sub(r'^（|）$', '', t)
    t = re.sub(r'(は|が)?((?:本文|画像|写真|本文の続き|図版)(?:で|を見て))?[（(]?要確認[）)]?$', lambda m: ('を' if m.group(1) else 'を') + (m.group(2) or '') + '確かめる', t)
    t = t.replace('要確認', '確かめる')
    return t


def todo_of(r, cor, override):
    """要確認の行で、人が何を確かめればよいかを一言で書く。"""
    parts = []
    if override:
        parts.append(override)
    else:
        for k in ['建造物', '建物', '銘記場所', '瓦師名', '銘記年号', '備考']:
            for sent in re.split(r'[。]', blank(r.get(k))):
                for piece in re.findall(r'[^（）。]*要確認[^（）。]*', sent):
                    ph = _todo_phrase(piece)
                    if ph and ph not in parts and len(ph) > 3:
                        parts.append(ph)
    for c in cor:
        if c.get('状態') == '未決':
            parts.append(f"{c['列']}の読みを決める（今「{c.get('今の値') or c.get('元の値')}」、別の読み「{c.get('別の読み・直し案')}」）")
    ks = _komas(r)
    koma = ('NDL コマ' + '・'.join(ks)) if ks else '出典のページ'
    nm = blank(r.get('瓦師名'))
    nm = '' if nm in ('', '＊', '□') else nm
    yr = blank(r.get('銘記年号'))
    yr = '' if yr in ('', '＊') else yr
    oth = blank(r.get('その他銘記'))
    bits = ([f"瓦師名「{nm}」"] if nm else []) + ([f"年「{yr}」"] if yr else []) + ([f"銘の文{oth}" if oth.startswith("「") else f"銘の文「{oth}」"] if oth and not nm and oth != '＊' else [])
    what = 'と'.join(bits) if bits else '銘の文'
    st = r.get('確認の状態')
    if st == '写真あり（照合前）':
        parts.append(f"{koma} の写真で銘を見て、{what}が合うか確かめる")
    elif st == '本文だけ' and not parts:
        src = '機械で読んだ字（OCR）から取った行なので、' if 'OCR' in blank(r.get('備考')) else ''
        parts.append(f"{src}{koma} の本文を開き、{what}が本文どおりか確かめる")
    elif parts and ks and not any('コマ' in x for x in parts):
        parts[-1] += f"（{koma}）"
    return '／'.join(parts)


def pages_of(r, chk, cor, pg):
    """NDLの該当ページ。「資料番号/コマ/種別/図版の番号」を「; 」でつなぐ。種別は 図版 か 本文。図版の番号は分かる時だけ"""
    seen = OrderedDict()
    where = {}
    def add(pid, k, kind, fig=''):
        if fig:
            where[(pid, str(int(k)))] = fig.replace('/', '／').replace(';', '；')
        key = (pid, str(int(k)))
        if key not in seen:
            seen[key] = kind
            return
        have = seen[key].split('・')
        if kind in have or (kind == '本文（検索）'):
            return  # 手で確かめた種別があれば自動検索の印は付けない
        have = [h for h in have if h != '本文（検索）'] + [kind]
        seen[key] = '・'.join(sorted(set(have), key=['図版', '本文'].index))
    m = re.search(r'dl\.ndl\.go\.jp/pid/(\d+)/1/(\d+)', r.get('写真') or '')
    if m:
        add(m.group(1), m.group(2), '図版')
    for c in chk:
        kind = '図版' if c['確認の状態'].startswith('写真') or c['写真'] else '本文'
        fig = c.get('図版の番号') or ''
        m = re.search(r'dl\.ndl\.go\.jp/pid/(\d+)/1/(\d+)', c['写真'] or '')
        if m:
            add(m.group(1), m.group(2), '図版', fig)
        for pid, k in koma_refs(c['根拠（資料番号・コマ）']):
            add(pid, k, kind, fig if kind == '図版' else '')
    for pid, k in koma_refs(r.get('備考')):
        add(pid, k, '本文')
    for c in cor:
        for pid, k in koma_refs(c['根拠（資料番号・コマ）']):
            add(pid, k, '図版' if c['読み方'] in ('写真', '画像') else '本文')
    for x in pg:
        add(x['NDL資料番号'], x['コマ'], x['種別'] or '本文')
    return '; '.join(f'{p}/{k}/{v}' + (f'/{where[(p, k)]}' if (p, k) in where else '') for (p, k), v in seen.items())


def main():
    rows = list(csv.DictReader(open(KCSV, encoding='utf-8-sig')))
    cat = None
    if CATALOG:
        cat = [x for x in json.load(open(CATALOG, encoding='utf-8')) if x.get('title')]

    # 既にある番号を引き継ぐ
    old_s = list(csv.DictReader(open(SCSV, encoding='utf-8-sig'))) if os.path.exists(SCSV) else []
    s_by_key = {}
    for s in old_s:  # 代表名を先に、別名は他の代表名とぶつからない時だけ
        s_by_key[norm_name(s['代表名'])] = s['瓦師ID']
    for s in old_s:
        for a in [x for x in s['別名'].split('／') if x]:
            s_by_key.setdefault(norm_name(a), s['瓦師ID'])
    next_s = max([int(s['瓦師ID'][1:]) for s in old_s] + [0]) + 1
    old_r = list(csv.DictReader(open(RCSV, encoding='utf-8-sig'))) if os.path.exists(RCSV) else []
    r_by_key = {x['キー']: x for x in old_r}
    next_r = max([int(x['報告書ID'][1:]) for x in old_r] + [0]) + 1

    # 瓦師
    groups = defaultdict(list)
    for r in rows:
        k = person_key(r)
        if not k:
            continue
        groups[k].append(r)
    sid = {}
    for k in sorted(groups, key=lambda k: min(int(r['id']) for r in groups[k])):
        if k in s_by_key:
            sid[k] = s_by_key[k]
        else:
            sid[k] = 'K%04d' % next_s; next_s += 1

    # 報告書（1冊を1行。同じ本は資料番号か書名でまとめる）
    # 手で決めた「建物→報告書」の対応（自動の照合より先に使う）
    hand = {}
    if os.path.exists(MAPCSV):
        for x in csv.DictReader(open(MAPCSV, encoding='utf-8-sig')):
            hand[(x['建造物'], x['建物'])] = x
    def rkey(r):
        title = blank(r['報告書名'])
        hm = hand.get((blank(r['建造物']), blank(r['建物']))) or hand.get((blank(r['建造物']), '*'))
        if hm and (not title or tnorm(hm['書名'])[:8] in tnorm(title)):
            m = {'title': hm['書名'], 'pub_year': hm['刊行年'], 'digital_url': 'https://dl.ndl.go.jp/pid/' + hm['NDL資料番号']}
            return 'P:' + hm['NDL資料番号'], m, '手で対応（report_map.csv）: ' + hm['根拠']
        m, how = match_catalog(cat, blank(r['建造物']), blank(r['建物']), title)
        if m:
            k = 'P:' + (pid_of(m) or tnorm(m['title']))
        elif title:
            k = 'T:' + re.sub(r'[.．]|[(（][^)）]*[)）]$', '', tnorm(re.split(r'[:：]', title)[0]))
        else:
            k = 'B:' + blank(r['建造物']) + '|' + blank(r['建物'])
        return k, m, how
    rgroups = defaultdict(list); rmeta = {}
    for r in rows:
        if not (blank(r['建造物']) or blank(r['報告書名'])):
            continue
        k, m, how = rkey(r)
        r['_rkey'] = k
        rgroups[k].append(r)
        rmeta.setdefault(k, (m, how, blank(r['報告書名'])))
    rid = {}; rinfo = {}
    for k in sorted(rgroups, key=lambda k: min(int(r['id']) for r in rgroups[k])):
        rid[k] = r_by_key[k]['報告書ID'] if k in r_by_key else 'R%03d' % next_r
        if k not in r_by_key:
            next_r += 1
        rr = rgroups[k]; m, how, title = rmeta[k]
        prev = r_by_key.get(k)
        hand = prev and prev.get('照合のしかた', '').startswith('手')
        rinfo[k] = {
            '報告書ID': rid[k], 'キー': k,
            '書名': prev['書名'] if hand else (re.sub(r'[\s　]+', '', m['title']) if m else title),
            '刊行年': prev['刊行年'] if hand else (str(m.get('pub_year') or '') if m else ''),
            'NDL資料番号': prev['NDL資料番号'] if hand else pid_of(m),
            '建造物': '／'.join(OrderedDict.fromkeys(blank(r['建造物']) for r in rr if blank(r['建造物']))),
            '建物': '／'.join(OrderedDict.fromkeys(blank(r['建物']) for r in rr if blank(r['建物']))),
            '件数': str(len(rr)),
            '照合のしかた': prev['照合のしかた'] if hand else how,
        }

    # 手で確かめた結果（確認の状態・銘の種類・写真）
    checks = {}
    pages = {}
    if os.path.exists(PAGECSV):
        for x in csv.DictReader(open(PAGECSV, encoding='utf-8-sig')):
            pages.setdefault(x['刻印のid'], []).append(x)
    cors = {}
    if os.path.exists(CORCSV):
        for x in csv.DictReader(open(CORCSV, encoding='utf-8-sig')):
            cors.setdefault(x['刻印のid'], []).append(x)
    if os.path.exists(CHKCSV):
        for x in csv.DictReader(open(CHKCSV, encoding='utf-8-sig')):
            checks.setdefault(x['刻印のid'], []).append(x)

    # 同じ瓦が別の資料にも載っている行（same_tile.csv のグループ）
    same = {}
    if os.path.exists(SAMECSV):
        grp = defaultdict(list)
        for x in csv.DictReader(open(SAMECSV, encoding='utf-8-sig')):
            grp[x['グループ']].append(x['刻印のid'])
        for ids in grp.values():
            for i in ids:
                same[i] = [j for j in ids if j != i]

    todo = {}
    if os.path.exists(TODOCSV):
        for x in csv.DictReader(open(TODOCSV, encoding='utf-8-sig')):
            if x.get('確認すること'):
                todo[x['刻印のid']] = x['確認すること']

    # kawara.csv に付ける列
    for r in rows:
        r['瓦師ID'] = sid.get(person_key(r), '')
        r['報告書ID'] = rid.get(r.get('_rkey'), '')
        r['銘の種類'] = kind_of(r)
        r['確認の状態'] = '手入力（未分類）' if int(r['id']) <= 483 else (r.get('確認の状態') if r.get('確認の状態') not in ('', '手入力（未分類）') else '本文だけ')
        for c in checks.get(r['id'], []):
            if c['確認の状態']:
                r['確認の状態'] = c['確認の状態']
            if c['銘の種類']:
                r['銘の種類'] = c['銘の種類']
            if c['写真'] and not blank(r['写真']):
                r['写真'] = c['写真']  # 元の値が空の時だけ入れる
        r['西暦年'] = year_of(r)
        r['瓦師所在の今の市町村'] = city_of(r)
        r['出典の種類'] = '付録の調査（修理した建物ではない）' if blank(r['備考']).startswith('付録の調査') else '修理の報告書'
        r['同じ瓦の行'] = '／'.join(same.get(r['id'], []))
        r['NDLのページ'] = pages_of(r, checks.get(r['id'], []), cors.get(r['id'], []), pages.get(r['id'], []))
        r['確認すること'] = todo_of(r, cors.get(r['id'], []), todo.get(r['id'], ''))
    with open(KCSV, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=BASE + ADDED, extrasaction='ignore', lineterminator='\n')
        w.writeheader(); w.writerows(rows)

    # kawarashi.csv
    keys = sorted(groups, key=lambda k: sid[k])
    out = []
    for k in keys:
        rr = groups[k]
        names = list(OrderedDict.fromkeys(blank(r['瓦師名']) for r in rr))
        rep = max(names, key=lambda n: (sum(blank(r['瓦師名']) == n for r in rr), len(n)))
        yrs = sorted(int(r['西暦年']) for r in rr if r['西暦年'])
        cand = []
        mycity = {r['瓦師所在の今の市町村'] for r in rr if r['瓦師所在の今の市町村']}
        for k2 in keys:
            if k2 == k:
                continue
            a, b = strip_title(k), strip_title(k2)
            short = a if len(a) <= len(b) else b
            if len(short) < 2 or short in GENERIC or not (a == b or a in b or b in a):
                continue
            c2 = {r['瓦師所在の今の市町村'] for r in groups[k2] if r['瓦師所在の今の市町村']}
            if mycity and c2 and not (mycity & c2):
                continue
            cand.append(sid[k2])
        # 一族かもしれない: 苗字が同じで、今の市町村が同じ（どちらも空なら同じ建造物）。同じ人の候補は除く
        fam = []
        sn = surname_of(k)
        if sn:
            mybld = {blank(r['建造物']) for r in rr if blank(r['建造物'])}
            for k2 in keys:
                if k2 == k or sid[k2] in cand or surname_of(k2) != sn:
                    continue
                c2 = {r['瓦師所在の今の市町村'] for r in groups[k2] if r['瓦師所在の今の市町村']}
                b2 = {blank(r['建造物']) for r in groups[k2] if blank(r['建造物'])}
                if (mycity and c2 and (mycity & c2)) or (not mycity and not c2 and (mybld & b2)):
                    fam.append(sid[k2])
        note = '／'.join(OrderedDict.fromkeys(SAME_PERSON_ROWS[r['id']][1] for r in rr if r['id'] in SAME_PERSON_ROWS))
        out.append({'瓦師ID': sid[k], '代表名': rep, '別名': '／'.join(n for n in names if n != rep),
                    '所在（記載）': '／'.join(OrderedDict.fromkeys(blank(r['瓦師所在']) for r in rr if blank(r['瓦師所在']))),
                    '今の市町村': '／'.join(OrderedDict.fromkeys(r['瓦師所在の今の市町村'] for r in rr if r['瓦師所在の今の市町村'])),
                    '最初の西暦年': str(yrs[0]) if yrs else '', '最後の西暦年': str(yrs[-1]) if yrs else '',
                    '件数': str(len(rr)),
                    '建造物': '／'.join(OrderedDict.fromkeys(blank(r['建造物']) for r in rr if blank(r['建造物']))),
                    '同じ人かもしれない瓦師ID（要確認）': '／'.join(cand),
                    '一族かもしれない瓦師ID（苗字と地域が同じ・要確認）': '／'.join(fam), 'まとめた根拠': note})
    with open(SCSV, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()), lineterminator='\n'); w.writeheader(); w.writerows(out)

    with open(RCSV, 'w', encoding='utf-8', newline='') as f:
        cols = ['報告書ID','書名','刊行年','NDL資料番号','建造物','建物','件数','照合のしかた','キー']
        w = csv.DictWriter(f, fieldnames=cols, lineterminator='\n'); w.writeheader()
        w.writerows(sorted(rinfo.values(), key=lambda x: x['報告書ID']))
    # 主な瓦師の家系と産地（keifu_groups.csv の条件で行を集め、年代順に並べる）
    nk = 0
    if os.path.exists(KGCSV):
        def hit(cond, val):
            if not cond:
                return True
            neg = cond.startswith('!')
            m = re.search(cond[1:] if neg else cond, val or '')
            return (not m) if neg else bool(m)
        kf = []
        for g in csv.DictReader(open(KGCSV, encoding='utf-8-sig')):
            got = [r for r in rows if hit(g['瓦師名の条件'], r['瓦師名']) and hit(g['瓦師所在の条件'], r['瓦師所在'])
                   and hit(g['役職の条件'], r['役職']) and hit(g['建造物所在の条件'], r['建造物所在'])]
            got.sort(key=lambda r: (r['西暦年'] == '', int(r['西暦年'] or 0), int(r['id'])))
            for r in got:
                kf.append({'グループ': g['グループ'], '種類': g['種類'], '刻印のid': r['id'], '西暦年': r['西暦年'],
                           '銘記年号': blank(r['銘記年号']), '瓦師名': blank(r['瓦師名']), '役職': blank(r['役職']),
                           '瓦師所在': blank(r['瓦師所在']), '建造物': blank(r['建造物']), '建物': blank(r['建物']),
                           '銘記場所': blank(r['銘記場所']), '銘の種類': r['銘の種類'], '確認の状態': r['確認の状態'],
                           '瓦師ID': r['瓦師ID']})
        with open(KFCSV, 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['グループ','種類','刻印のid','西暦年','銘記年号','瓦師名','役職','瓦師所在','建造物','建物','銘記場所','銘の種類','確認の状態','瓦師ID'], lineterminator='\n')
            w.writeheader(); w.writerows(kf)
        nk = len(kf)
    print(len(rows), 'rows;', len(out), 'kawarashi;', len(rinfo), 'reports;', nk, 'keifu')

if __name__ == '__main__':
    main()
