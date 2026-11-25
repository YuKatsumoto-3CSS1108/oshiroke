from geopy.distance import geodesic
import random

# 全アルゴリズム共通：2点間の直線距離（km）を計算する関数
def calc_distance(spot1, spot2):
    return geodesic((spot1['lat'], spot1['lon']), (spot2['lat'], spot2['lon'])).km

#ここからアルゴリズム
def get_shortest_route(start_spot, other_spots):
    # 1. まず貪欲法で初期ルートを作る
    unvisited = other_spots[:]
    current = start_spot
    route = [start_spot]
    while unvisited:
        next_spot = min(unvisited, key=lambda s: calc_distance(current, s))
        route.append(next_spot)
        current = next_spot
        unvisited.remove(next_spot)
        
    # 2. 2-opt法で経路の交差を解く
    improved = True
    while improved:
        improved = False
        for i in range(1, len(route) - 2):
            for j in range(i + 1, len(route)):
                if j - i == 1:
                    continue
                # 繋ぎ変えた場合の距離の差分を比較
                d1 = calc_distance(route[i-1], route[i]) + calc_distance(route[j-1], route[j])
                d2 = calc_distance(route[i-1], route[j-1]) + calc_distance(route[i], route[j])
                if d2 < d1:
                    # 順番を反転させて繋ぎ直す
                    route[i:j] = reversed(route[i:j])
                    improved = True
                    
    total_dist = sum(calc_distance(route[k], route[k+1]) for k in range(len(route)-1))
    return route, total_dist