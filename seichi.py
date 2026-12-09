import folium
import requests
import streamlit as st
from bs4 import BeautifulSoup
from streamlit_folium import st_folium

# 自作経路計算モジュールの読み込み
from route import get_shortest_route

# ページ全体の設定（ワイドモード）
st.set_page_config(layout="wide", page_title="オシロケ - 聖地巡礼ナビ")

# GoogleマイマップのKML直接取得URL（mid= の後ろを自分のマップIDに変更）
MYMAP_KML_URL = "https://www.google.com/maps/d/kml?mid=1iTI00qMMh64wMLaHyeLZzWS58W2mFlY&hl=ja&ll=35.36711238661747%2C139.2850327602514&z=16&forcekml=1"
LOCAL_KML_PATH = "mymap.kml"


# --- 1. GoogleマイマップからKMLを直接読み込む関数 ---
@st.cache_data(ttl=60)  # 60秒ごとに自動で最新データを再取得
def load_kml_data(kml_url, fallback_path=LOCAL_KML_PATH):
    xml_text = None
    data_source = "ローカル (mymap.kml)"

    # マップIDが設定されていればGoogleマイマップから取得を試みる
    if "あなたのマップID" not in kml_url:
        try:
            res = requests.get(kml_url, timeout=10)
            res.raise_for_status()
            res.encoding = "utf-8"  # 日本語の文字化け防止
            if "<kml" in res.text:
                xml_text = res.text
                data_source = "Googleマイマップ (自動連携)"
        except Exception:
            pass

    # 取得失敗または未設定時はローカルのバックアップファイルを使用
    if xml_text is None:
        with open(fallback_path, "r", encoding="utf-8") as f:
            xml_text = f.read()

    soup = BeautifulSoup(xml_text, "xml")
    spots = []

    for pm in soup.find_all("Placemark"):
        name_tag = pm.find("name")
        name = name_tag.text.strip() if name_tag else "名称不明"

        coord_tag = pm.find("coordinates")
        if not coord_tag:
            continue

        coords = coord_tag.text.strip().split(",")
        lon = float(coords[0])
        lat = float(coords[1])

        anime = "未分類"
        area = "未分類"
        detail = ""

        ext_data = pm.find("ExtendedData")
        if ext_data:
            for d in ext_data.find_all(["Data", "SimpleData"]):
                attr_name = d.get("name", "")
                val_tag = d.find("value")
                val_text = val_tag.text.strip() if val_tag else d.text.strip()

                if attr_name == "作品名":
                    anime = val_text
                elif attr_name == "エリア":
                    area = val_text
                elif attr_name in ["詳細", "説明", "description"]:
                    detail = val_text

        spots.append(
            {
                "聖地名": name,
                "lat": lat,
                "lon": lon,
                "作品名": anime,
                "エリア": area,
                "詳細": detail,
            }
        )

    return spots, data_source


# --- 2. OSRMから実道路の徒歩ルートを取得する関数 ---
@st.cache_data(ttl=3600)  # 同一ルートの重複リクエストを防止
def get_osrm_route(route_spots):
    """
    最適ルートのリストを受け取り、OSRMから実際の徒歩道路に沿った
    座標リスト [[lat, lon], ...] と実距離(km)を返す
    """
    coords_str = ";".join([f"{spot['lon']},{spot['lat']}" for spot in route_spots])
    url = f"https://routing.openstreetmap.de/routed-foot/route/v1/foot/{coords_str}?overview=full&geometries=geojson"
    headers = {"User-Agent": "OshirokeApp/1.0 (University Graduation Research)"}

    try:
        res = requests.get(url, headers=headers, timeout=10)
        res.raise_for_status()
        data = res.json()

        if data.get("code") == "Ok" and data.get("routes"):
            # GeoJSONの [経度, 緯度] を Folium用の [緯度, 経度] に反転
            raw_coords = data["routes"][0]["geometry"]["coordinates"]
            folium_coords = [[lat, lon] for lon, lat in raw_coords]
            real_distance_km = data["routes"][0]["distance"] / 1000.0
            return folium_coords, real_distance_km

    except Exception:
        pass

    # 通信エラー時のフォールバック（地点間を直線で結ぶ）
    fallback_coords = [[spot["lat"], spot["lon"]] for spot in route_spots]
    return fallback_coords, None


# --- 3. ナンバリング付きカスタムアイコン作成関数 ---
def create_number_icon(number, bg_color="#E63946"):
    html_code = f"""
    <div style="
        font-size: 11pt;
        color: white;
        background-color: {bg_color};
        border-radius: 50%;
        width: 28px;
        height: 28px;
        display: flex;
        justify-content: center;
        align-items: center;
        font-weight: bold;
        box-shadow: 0 2px 5px rgba(0,0,0,0.4);
        border: 2px solid white;
    ">{number}</div>
    """
    return folium.DivIcon(html=html_code, icon_size=(28, 28), icon_anchor=(14, 14))


# --- 4. セッション状態の初期化とリセット関数 ---
if "added_spots" not in st.session_state:
    st.session_state.added_spots = []
if "best_route" not in st.session_state:
    st.session_state.best_route = None
if "distance" not in st.session_state:
    st.session_state.distance = 0.0
if "route_coords" not in st.session_state:
    st.session_state.route_coords = None


def reset_route():
    st.session_state.best_route = None
    st.session_state.distance = 0.0
    st.session_state.route_coords = None


# --- 5. データの読み込みと統合 ---
base_spots, data_source = load_kml_data(MYMAP_KML_URL)
spots_data = base_spots + st.session_state.added_spots
anime_list = sorted(list(set([spot["作品名"] for spot in spots_data])))


# --- 6. サイドバー（操作パネル） ---
with st.sidebar:
    st.header("🎯 聖地の絞り込み")

    # 作品選択
    selected_anime = st.selectbox("作品名を選択", anime_list, on_change=reset_route)
    filtered_by_anime = [s for s in spots_data if s["作品名"] == selected_anime]

    # エリア選択
    area_list = sorted(list(set([spot["エリア"] for spot in filtered_by_anime])))
    selected_area = st.selectbox("エリアを選択", area_list, on_change=reset_route)
    filtered_spots = [s for s in filtered_by_anime if s["エリア"] == selected_area]

    # 聖地マルチセレクト
    spot_names = [s["聖地名"] for s in filtered_spots]
    selected_spot_names = st.multiselect(
        "行きたい聖地を選択",
        spot_names,
        default=spot_names,
        on_change=reset_route,
    )
    selected_spots_data = [
        s for s in filtered_spots if s["聖地名"] in selected_spot_names
    ]

    # スタート地点の明示的選択
    start_spot_name = None
    if len(selected_spots_data) >= 2:
        selected_spot_options = [s["聖地名"] for s in selected_spots_data]
        start_spot_name = st.selectbox(
            "🚩 スタート地点を選択", selected_spot_options, on_change=reset_route
        )

    # ユーザーによる聖地の一時追加フォーム
    st.write("---")
    with st.expander("➕ 独自の聖地を一時追加"):
        with st.form("add_spot_form"):
            new_name = st.text_input("聖地名")
            new_anime = st.text_input("作品名", value=selected_anime)
            new_area = st.text_input("エリア", value=selected_area)
            new_lat = st.number_input("緯度", value=35.3388, format="%.6f")
            new_lon = st.number_input("経度", value=139.4893, format="%.6f")
            new_detail = st.text_area("詳細メモ", value="ユーザー追加地点")

            submitted = st.form_submit_button("リストに追加")
            if submitted and new_name:
                new_spot = {
                    "聖地名": new_name,
                    "lat": new_lat,
                    "lon": new_lon,
                    "作品名": new_anime,
                    "エリア": new_area,
                    "詳細": new_detail,
                }
                st.session_state.added_spots.append(new_spot)
                reset_route()
                st.rerun()

    st.write("---")

    # ルート計算ボタン
    if st.button("🚀 最適ルートを計算する"):
        if len(selected_spots_data) >= 2 and start_spot_name:
            start_spot = [
                s for s in selected_spots_data if s["聖地名"] == start_spot_name
            ][0]
            other_spots = [
                s for s in selected_spots_data if s["聖地名"] != start_spot_name
            ]

            with st.spinner("最適ルートと徒歩経路を計算中..."):
                best_route, straight_dist = get_shortest_route(start_spot, other_spots)
                route_coords, real_dist = get_osrm_route(best_route)

                st.session_state.best_route = best_route
                st.session_state.route_coords = route_coords
                st.session_state.distance = (
                    real_dist if real_dist is not None else straight_dist
                )
        else:
            st.warning("ルート計算には2箇所以上の聖地を選択してください。")

    # 計算結果とGoogleマップ連携リンクの表示
    if st.session_state.best_route:
        best_route = st.session_state.best_route
        distance = st.session_state.distance

        col1, col2 = st.columns(2)
        col1.metric("総移動距離", f"{distance:.2f} km")
        col2.metric("予想徒歩時間", f"{int(distance / 4.0 * 60)} 分")

        route_str = " ➔ ".join([spot["聖地名"] for spot in best_route])
        st.write(f"**巡回ルート**: {route_str}")

        origin = f"{best_route[0]['lat']},{best_route[0]['lon']}"
        destination = f"{best_route[-1]['lat']},{best_route[-1]['lon']}"
        waypoints_list = [f"{spot['lat']},{spot['lon']}" for spot in best_route[1:-1]]
        waypoints = "|".join(waypoints_list)

        if waypoints:
            gmaps_url = (
                f"https://www.google.com/maps/dir/?api=1&origin={origin}"
                f"&destination={destination}&waypoints={waypoints}&travelmode=walking"
            )
        else:
            gmaps_url = (
                f"https://www.google.com/maps/dir/?api=1&origin={origin}"
                f"&destination={destination}&travelmode=walking"
            )

        st.markdown(f"### [🗺️ Googleマップでナビを開始する]({gmaps_url})")

        if len(best_route) > 11:
            st.info(
                "※ Googleマップの仕様上、12箇所以上のルートは一部経由地が省略される場合があります。"
            )

    # マイマップデータの手動再取得ボタンと現在の取得元表示
    st.write("---")
    st.caption(f"読み込み元: {data_source}")
    if st.button("🔄 マイマップから最新データを再取得"):
        load_kml_data.clear()
        reset_route()
        st.rerun()


# --- 7. メインエリア（地図表示） ---
st.title("📍 聖地巡礼ナビ「オシロケ」")
st.caption("※ スマホでご覧の方は、左上の「>」から作品・聖地を選択してください。")

# 中心座標とズームの動的計算
if selected_spots_data:
    avg_lat = sum(s["lat"] for s in selected_spots_data) / len(selected_spots_data)
    avg_lon = sum(s["lon"] for s in selected_spots_data) / len(selected_spots_data)
    zoom_level = 14
else:
    avg_lat, avg_lon = 35.3388, 139.4893
    zoom_level = 13

m = folium.Map(location=[avg_lat, avg_lon], zoom_start=zoom_level)

# 描画処理
if st.session_state.best_route:
    # 実際の道路網に沿った青いルート線を描画
    if st.session_state.route_coords:
        folium.PolyLine(
            locations=st.session_state.route_coords,
            color="#0078FF",
            weight=5,
            opacity=0.8,
        ).add_to(m)

    # 最適ルート順にナンバリング付きピンを立てる（1番のみ緑色、2番以降は赤色）
    for idx, spot in enumerate(st.session_state.best_route, 1):
        popup_text = f"<b>{idx}. {spot['聖地名']}</b><br>{spot['詳細']}"
        bg_color = "#2A9D8F" if idx == 1 else "#E63946"

        folium.Marker(
            location=[spot["lat"], spot["lon"]],
            popup=popup_text,
            tooltip=f"{idx}. {spot['聖地名']}",
            icon=create_number_icon(idx, bg_color=bg_color),
        ).add_to(m)

else:
    # 計算前は選択中の全聖地に青色の標準ピンを立てる
    for spot in selected_spots_data:
        popup_text = f"<b>{spot['聖地名']}</b><br>{spot['詳細']}"
        folium.Marker(
            location=[spot["lat"], spot["lon"]],
            popup=popup_text,
            tooltip=spot["聖地名"],
            icon=folium.Icon(color="blue", icon="info-sign"),
        ).add_to(m)

st_folium(m, use_container_width=True, height=700)