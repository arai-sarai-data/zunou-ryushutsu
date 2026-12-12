"""頭脳流出マップ：OpenAlex の研究者（著者）を無作為に抽出し、所属機関の国が年とともにどう変わったかから、
国・分野ごとの研究人材の出入りを推計する。"""
import json
import os
import time
from collections import Counter, defaultdict

from lib import oc

API = "https://api.openalex.org/authors"
SEEDS = int(os.environ.get("ZR_SEEDS", "10"))     # 1シード＝1万人
MAILTO = os.environ.get("OPENALEX_MAILTO", "arai-sarai-data@proton.me")
NAMES = {"JP": "日本", "US": "米国", "CN": "中国", "GB": "英国", "DE": "ドイツ", "FR": "フランス", "KR": "韓国", "IN": "インド", "CA": "カナダ",
         "AU": "オーストラリア", "IT": "イタリア", "ES": "スペイン", "NL": "オランダ", "CH": "スイス", "SE": "スウェーデン", "BR": "ブラジル",
         "TW": "台湾", "SG": "シンガポール", "HK": "香港", "RU": "ロシア", "IR": "イラン", "TR": "トルコ", "SA": "サウジアラビア", "PK": "パキスタン",
         "BE": "ベルギー", "AT": "オーストリア", "DK": "デンマーク", "NO": "ノルウェー", "FI": "フィンランド", "IL": "イスラエル", "PL": "ポーランド",
         "PT": "ポルトガル", "IE": "アイルランド", "NZ": "ニュージーランド", "MX": "メキシコ", "AR": "アルゼンチン", "CL": "チリ", "ZA": "南アフリカ",
         "EG": "エジプト", "MY": "マレーシア", "TH": "タイ", "VN": "ベトナム", "ID": "インドネシア", "PH": "フィリピン", "BD": "バングラデシュ",
         "NG": "ナイジェリア", "GR": "ギリシャ", "CZ": "チェコ", "HU": "ハンガリー", "AE": "アラブ首長国連邦", "QA": "カタール", "CO": "コロンビア"}


def oa(params, cache):
    p = dict(params)
    p["mailto"] = MAILTO
    if os.environ.get("OPENALEX_KEY"):
        p["api_key"] = os.environ["OPENALEX_KEY"]
    for i in range(6):
        try:
            return oc.get(API, params=p, as_json=True, cache=cache, retries=2)
        except oc.DataError as e:
            oc.log("openalex wait", e)
            time.sleep(60 * (i + 1))
    raise oc.DataError("OpenAlexから取得できません")


def country_by_year(aff):
    yc = defaultdict(Counter)
    for a in aff or []:
        cc = (a.get("institution") or {}).get("country_code")
        if not cc:
            continue
        for y in a.get("years") or []:
            yc[y][cc] += 1
    return {y: c.most_common(1)[0][0] for y, c in yc.items()}


def run():
    authors = []
    for seed in range(1, SEEDS + 1):
        for page in range(1, 51):
            j = oa({"sample": 10000, "seed": seed, "per_page": 200, "page": page, "filter": "works_count:>9",
                    "select": "id,affiliations,topics,works_count"}, "a_%d_%d.json" % (seed, page))
            res = j.get("results", [])
            authors += res
            if len(res) < 200:
                break
        oc.log("seed", seed, len(authors))
    oc.check(len(authors) > 20000, "研究者の標本が少なすぎます(%d)" % len(authors))
    seen = set()
    stay = Counter()            # 国ごとの標本数（最新の所属国）
    flow = Counter()            # (from, to)
    flow_field = Counter()      # (country, field, +1/-1)
    field_n = Counter()
    for a in authors:
        if a["id"] in seen:
            continue
        seen.add(a["id"])
        cy = country_by_year(a.get("affiliations"))
        if len(cy) < 3:
            continue
        ys = sorted(cy)
        if ys[-1] - ys[0] < 3:
            continue
        first, last = cy[ys[0]], cy[ys[-1]]
        field = ((a.get("topics") or [{}])[0].get("field") or {}).get("display_name", "")
        stay[last] += 1
        field_n[(last, field)] += 1
        if first != last:
            flow[(first, last)] += 1
            flow_field[(first, field, "out")] += 1
            flow_field[(last, field, "in")] += 1
    n_used = sum(stay.values())
    oc.check(n_used > 10000, "所属の履歴がある研究者が少なすぎます(%d)" % n_used)
    oc.check(sum(flow.values()) > n_used * 0.02, "移動した研究者が少なすぎます")
    inn, out = Counter(), Counter()
    for (a, b), v in flow.items():
        out[a] += v; inn[b] += v
    try:
        EN = {w["a2"]: w["n"] for w in json.loads((oc.ROOT / "docs" / "world.json").read_text(encoding="utf-8"))}
    except Exception:  # noqa
        EN = {}
    name = lambda c: NAMES.get(c, EN.get(c, c))
    name_en = lambda c: EN.get(c, c)
    countries = []
    for c in set(inn) | set(out):
        base = stay[c] + out[c] - inn[c]     # 最初にその国にいた人数
        if stay[c] < 100:
            continue
        top_to = Counter({b: v for (a, b), v in flow.items() if a == c}).most_common(3)
        top_from = Counter({a: v for (a, b), v in flow.items() if b == c}).most_common(3)
        countries.append({"country": name(c), "country_en": name_en(c), "cc": c, "net": (inn[c] - out[c]) / max(base, 1), "in": inn[c], "out": out[c], "n": stay[c],
                          "to": "・".join(name(x) for x, _ in top_to), "from": "・".join(name(x) for x, _ in top_from)})
    countries.sort(key=lambda x: x["net"])
    pairs = sorted([{"from": name(a), "to": name(b), "from_en": name_en(a), "to_en": name_en(b), "n": v, "rev": flow.get((b, a), 0), "ratio": v / max(flow.get((b, a), 0), 1)}
                    for (a, b), v in flow.items() if v >= 20], key=lambda x: -x["n"])
    jp_fields = []
    for (c, f, d), v in flow_field.items():
        pass
    fields = {f for (c, f) in field_n if c == "JP" and f}
    for f in fields:
        i, o = flow_field.get(("JP", f, "in"), 0), flow_field.get(("JP", f, "out"), 0)
        n = field_n.get(("JP", f), 0)
        if i + o + n >= 50:
            jp_fields.append({"field": f, "in": i, "out": o, "net": (i - o) / max(n + o - i, 1), "n": n})
    jp_fields.sort(key=lambda x: x["net"])
    jp_to = sorted([{"country": name(b), "country_en": name_en(b), "out": v, "back": flow.get((b, "JP"), 0)} for (a, b), v in flow.items() if a == "JP"], key=lambda x: -x["out"])
    ccols = [{"key": "country", "key_en": "country_en", "label": "国・地域", "label_en": "Country"}, {"key": "net", "label": "純流入率", "label_en": "Net inflow rate", "type": "num", "fmt": "pct", "bar": True},
             {"key": "in", "label": "流入（標本）", "label_en": "In (sample)", "type": "num"}, {"key": "out", "label": "流出（標本）", "label_en": "Out (sample)", "type": "num"},
             {"key": "to", "label": "主な行き先", "label_en": "Main destinations"}, {"key": "from", "label": "主な出身国", "label_en": "Main origins"}]
    meth = ("OpenAlex に登録された論文10本以上の研究者を%d万人無作為に抽出し、所属機関の国が記録された年が3年以上・期間が3年以上ある人について、"
            "最初の年の所属国と最新の年の所属国を比べました。純流入率＝（流入−流出）÷ 最初にその国にいた人数。標本からの推計で、最新の所属国が100人以上の国を載せています。" % SEEDS)
    meth_en = ("Random sample of %d0,000 OpenAlex authors with 10+ works. For those with 3+ years of affiliation records, first-year country vs latest country. "
               "Net inflow rate = (in - out) / people initially in the country." % SEEDS)
    MAP = {"iso": "cc", "value": "net", "diverging": True, "neg": "流出が多い", "pos": "流入が多い", "neg_en": "Net outflow", "pos_en": "Net inflow"}
    R = [{"id": "out", "map": MAP, "tab": "流出が多い国", "tab_en": "Net outflow", "title": "研究者が出ていく国（純流入率が低い順）", "title_en": "Countries losing researchers",
          "rows": countries, "columns": ccols, "method": meth, "method_en": meth_en, "share_label": "country", "share_value": "net"},
         {"id": "in", "map": MAP, "tab": "流入が多い国", "tab_en": "Net inflow", "title": "研究者が集まる国（純流入率が高い順）", "title_en": "Countries gaining researchers",
          "rows": countries[::-1], "columns": ccols, "method": meth, "method_en": meth_en, "share_label": "country", "share_value": "net"},
         {"id": "japan", "tab": "日本からの行き先", "tab_en": "From Japan", "title": "日本を出た研究者の行き先と、逆向きの移動", "title_en": "Where researchers leaving Japan go",
          "rows": jp_to, "method": meth, "method_en": meth_en, "share_label": "country", "share_value": "out",
          "columns": [{"key": "country", "key_en": "country_en", "label": "行き先", "label_en": "Destination"}, {"key": "out", "label": "日本→その国（標本）", "label_en": "Japan to", "type": "num", "bar": True},
                      {"key": "back", "label": "その国→日本（標本）", "label_en": "To Japan", "type": "num"}]},
         {"id": "jp-field", "tab": "日本・分野別", "tab_en": "Japan by field", "title": "日本の分野別 研究者の純流入率", "title_en": "Japan: net inflow by field",
          "rows": jp_fields, "method": meth, "method_en": meth_en, "share_label": "field", "share_value": "net",
          "columns": [{"key": "field", "label": "分野（英語）", "label_en": "Field"}, {"key": "net", "label": "純流入率", "label_en": "Net rate", "type": "num", "fmt": "pct", "bar": True},
                      {"key": "in", "label": "流入", "label_en": "In", "type": "num"}, {"key": "out", "label": "流出", "label_en": "Out", "type": "num"}]},
         {"id": "pairs", "tab": "国から国へ", "tab_en": "Flows", "title": "研究者の移動が多い国の組み合わせ", "title_en": "Largest country-to-country flows",
          "rows": pairs, "method": meth, "method_en": meth_en, "share_label": "from", "share_value": "n",
          "columns": [{"key": "from", "key_en": "from_en", "label": "出身", "label_en": "From"}, {"key": "to", "key_en": "to_en", "label": "行き先", "label_en": "To"},
                      {"key": "n", "label": "移動（標本）", "label_en": "Moves (sample)", "type": "num", "bar": True}, {"key": "rev", "label": "逆向き", "label_en": "Reverse", "type": "num"},
                      {"key": "ratio", "label": "片寄り（倍）", "label_en": "Imbalance (x)", "type": "num", "fmt": "1"}]}]
    jp = next((c for c in countries if c["cc"] == "JP"), None)
    top_to = jp_to[0]["country"] if jp_to else ""
    meta = {"data_period": "OpenAlex 公開時点",
            "headline": ("日本の研究者は、出ていく人が入ってくる人を上回り、純流入率は%.1f%%。最大の行き先は%s。" % (jp["net"] * 100, top_to)) if jp and jp["net"] < 0 else
                        ("日本の研究者の純流入率は%.1f%%。最大の行き先は%s。" % (jp["net"] * 100, top_to) if jp else None),
            "headline_en": ("Japan's net researcher inflow rate: %.1f%%." % (jp["net"] * 100)) if jp else None,
            "stats": [{"label": "調べた研究者（標本）", "label_en": "Researchers sampled", "value": n_used, "unit": "人"},
                      {"label": "国をまたいで移動した人", "label_en": "Moved country", "value": sum(flow.values()), "unit": "人"},
                      {"label": "日本の純流入率", "label_en": "Japan net inflow", "value": jp["net"] if jp else None, "fmt": "pct"}],
            "sources": [{"name": "OpenAlex", "org": "OurResearch", "url": "https://openalex.org/", "license": "CC0"}]}
    search = [{"n": c["country"], "s": c["cc"], "k": [["純流入率", "%.1f%%" % (c["net"] * 100)], ["主な行き先", c["to"]], ["主な出身国", c["from"]]]} for c in countries]
    oc.write(meta, R, search=search)


if __name__ == "__main__":
    oc.main(run)
