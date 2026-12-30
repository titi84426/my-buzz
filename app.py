import os
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import jieba
import pandas as pd
import requests
import streamlit as st
from wordcloud import WordCloud

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
STOPWORDS = set("新聞 報導 今天 今年 表示 曝光 直呼 網友 一次 這個 我們 他們 自己 什麼 如何 成為".split())

st.set_page_config(page_title="我的輿情觀測站", layout="wide")
st.title("我的輿情觀測站")


def split_terms(text):
    return [x.strip() for x in re.split("[,，、]", text) if x.strip()]


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_day(keyword, day):
    params = {"q": f"({keyword}) after:{day} before:{day + timedelta(days=1)}",
              "hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"}
    r = requests.get("https://news.google.com/rss/search", params=params, timeout=30)
    r.raise_for_status()
    time.sleep(0.5)
    return [{"話題": keyword, "時間": i.findtext("pubDate"), "標題": i.findtext("title"),
             "連結": i.findtext("link")} for i in ET.fromstring(r.content).iter("item")]


today = datetime.now(ZoneInfo("Asia/Taipei")).date()

with st.sidebar.form("search"):
    topics_text = st.text_input("話題（逗號分開比較，OR 合併）", "金馬獎 OR 金馬影展, 金鐘獎")
    include_text = st.text_input("必須包含（| 代表或，逗號代表而且）")
    exclude_text = st.text_input("排除詞（逗號分開）")
    start = st.date_input("開始日期", today - timedelta(days=14))
    end = st.date_input("結束日期", today)
    submitted = st.form_submit_button("開始查詢", type="primary")

if submitted:
    topics = split_terms(topics_text)
    if not topics or start > end or (end - start).days > 61:
        st.warning("請輸入話題，日期區間需在 62 天內，且開始日期不能晚於結束日期。")
        st.stop()

    days = [start + timedelta(days=n) for n in range(-1, (end - start).days + 1)]
    rows, failed = [], 0
    bar = st.progress(0.0, "抓取資料中")
    for n, (kw, day) in enumerate((k, d) for k in topics for d in days):
        try:
            rows += fetch_day(kw, day)
        except Exception:
            failed += 1
        bar.progress((n + 1) / (len(topics) * len(days)), f"抓取 {kw} {day}")
    bar.empty()
    if failed:
        st.warning(f"有 {failed} 次抓取失敗，數字可能偏低，請稍後再查。")

    df = pd.DataFrame(rows, columns=["話題", "時間", "標題", "連結"])
    df["日期"] = pd.to_datetime(df["時間"], utc=True).dt.tz_convert("Asia/Taipei").dt.date
    df = df[(df["日期"] >= start) & (df["日期"] <= end)].drop_duplicates(["話題", "連結"])

    for group in split_terms(include_text):
        pattern = "|".join(re.escape(x.strip()) for x in group.split("|") if x.strip())
        df = df[df["標題"].str.contains(pattern, case=False)]
    for word in split_terms(exclude_text):
        df = df[~df["標題"].str.contains(word, case=False, regex=False)]

    st.session_state["result"] = (df, topics, start, end)

if "result" not in st.session_state:
    st.info("在左側輸入話題和日期，再按「開始查詢」。")
    st.stop()

df, topics, start, end = st.session_state["result"]
if df.empty:
    st.warning("沒有符合的資料，請放寬條件。")
    st.stop()

counts_by_topic = df["話題"].value_counts()
for col, kw in zip(st.columns(len(topics)), topics):
    col.metric(kw, f"{counts_by_topic.get(kw, 0)} 則")

st.subheader("每日新聞篇數")
daily = (df.groupby(["日期", "話題"]).size().unstack(fill_value=0)
           .reindex(pd.date_range(start, end).date, fill_value=0))
st.line_chart(daily)

st.subheader("文字雲")
query_words = [w.strip('"() ') for kw in topics for w in re.split(r"\s+OR\s+|\s+", kw)]
for w in query_words:
    if w:
        jieba.add_word(w)
words = Counter()
for title in df.drop_duplicates("連結")["標題"]:
    for w in jieba.cut(title.rsplit(" - ", 1)[0]):
        w = w.strip()
        if (len(w) > 1 and w not in STOPWORDS and w not in query_words
                and not w.isdigit() and re.search(r"\w", w)):
            words[w] += 1

if words and os.path.exists(FONT):
    cloud = WordCloud(font_path=FONT, width=1200, height=600,
                      background_color="white", max_words=80)
    st.image(cloud.generate_from_frequencies(words).to_array())
else:
    st.caption("無法產生文字雲：沒有足夠詞彙，或缺少中文字型（檢查 packages.txt）。")

st.subheader("新聞列表")
table = df[["日期", "話題", "標題", "連結"]].sort_values("日期", ascending=False)
st.dataframe(table, hide_index=True,
             column_config={"連結": st.column_config.LinkColumn("連結", display_text="開啟")})
st.download_button("下載 CSV", table.to_csv(index=False).encode("utf-8-sig"),
                   "news.csv", "text/csv")
