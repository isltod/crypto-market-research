"""
Analyze Plateau vs Peak for Long and Short (Train Results)
=========================================================
1. Evaluates Neighborhood Stability (Plateau Robustness).
2. Evaluates Yearly Consistency (2021, 2022, 2023H1).
3. Directly tests the User Hypothesis:
   "Does Short become profitable and form a plateau under stricter parameters?"
"""

import os
import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LONG_CSV = os.path.join(BASE_DIR, "scratch", "train_long_results.csv")
SHORT_CSV = os.path.join(BASE_DIR, "scratch", "train_short_results.csv")


def compute_neighborhood_stability(df):
    """
    Computes percentage of adjacent parameter neighbors (+-1 step on Z, Vol, Tail)
    that also have Net% > 0.
    """
    z_map = {-4.0: 0, -3.5: 1, -3.0: 2, -2.5: 3, -2.0: 4, -1.5: 5}
    v_map = {1.5: 0, 2.0: 1, 2.5: 2, 3.0: 3, 3.5: 4, 4.0: 5}
    t_map = {0.0: 0, 0.2: 1, 0.3: 2, 0.4: 3, 0.5: 4, 0.6: 5}
    
    # Create lookup dict: (z_idx, v_idx, t_idx, exit_rule) -> net%
    lookup = {}
    for idx, row in df.iterrows():
        key = (z_map.get(row["z_oi"]), v_map.get(row["vol_mult"]), t_map.get(row["tail"]), row["exit_rule"])
        lookup[key] = row["net%"]
        
    plateau_scores = []
    plateau_avg_nets = []
    
    for idx, row in df.iterrows():
        zi = z_map.get(row["z_oi"])
        vi = v_map.get(row["vol_mult"])
        ti = t_map.get(row["tail"])
        rule = row["exit_rule"]
        
        neighbor_nets = []
        for dzi in [-1, 0, 1]:
            for dvi in [-1, 0, 1]:
                for dti in [-1, 0, 1]:
                    if dzi == 0 and dvi == 0 and dti == 0:
                        continue
                    n_key = (zi + dzi, vi + dvi, ti + dti, rule)
                    if n_key in lookup:
                        neighbor_nets.append(lookup[n_key])
                        
        if len(neighbor_nets) > 0:
            pos_ratio = np.mean(np.array(neighbor_nets) > 0.0) * 100.0
            avg_n_net = np.mean(neighbor_nets)
        else:
            pos_ratio = 0.0
            avg_n_net = 0.0
            
        plateau_scores.append(round(pos_ratio, 1))
        plateau_avg_nets.append(round(avg_n_net, 3))
        
    df["plateau_score%"] = plateau_scores
    df["neighbor_avg_net%"] = plateau_avg_nets
    return df


def analyze_results():
    df_l = pd.read_csv(LONG_CSV)
    df_s = pd.read_csv(SHORT_CSV)
    
    df_l = compute_neighborhood_stability(df_l)
    df_s = compute_neighborhood_stability(df_s)
    
    print("=" * 115)
    print("                    [TRAIN 구간 (2021-01-01 ~ 2023-06-30) 롱/숏 분리 고밀도 탐색 결과]")
    print("=" * 115)
    
    # 1. Macro Summary
    print("\n[1] 전체 4,320개 조합 거시 성적표 비교 (롱 2,160개 vs 숏 2,160개)")
    print("-" * 115)
    l_pos = (df_l["net%"] > 0).sum()
    s_pos = (df_s["net%"] > 0).sum()
    l_gate3 = (df_l["net%"] >= 0.15).sum()
    s_gate3 = (df_s["net%"] >= 0.15).sum()
    
    print(f"롱(Long) : 총 2,160개 중 Net > 0 달성 {l_pos:4d}개 ({l_pos/2160*100:5.1f}%) | Gate 3(Net>=+0.15%) 통과 {l_gate3:4d}개 ({l_gate3/2160*100:4.1f}%) | 평균 Net: {df_l['net%'].mean():+.3f}%")
    print(f"숏(Short): 총 2,160개 중 Net > 0 달성 {s_pos:4d}개 ({s_pos/2160*100:5.1f}%) | Gate 3(Net>=+0.15%) 통과 {s_gate3:4d}개 ({s_gate3/2160*100:4.1f}%) | 평균 Net: {df_s['net%'].mean():+.3f}%")
    
    # 2. Short Hypothesis Deep Dive
    print("\n" + "=" * 115)
    print("[2] 사용자 가설 정밀 검증: '숏(Short)은 더 엄격한 조건에서 고원을 형성하는가?'")
    print("=" * 115)
    
    # Compare varying strictness for Short
    print("\n--- [숏: 파라미터 엄격성 수준별 성과 추이] ---")
    levels = [
        ("전체 (전체 2,160개)", df_s),
        ("완화 조건 (Z <= -2.0, Vol >= 2.0x, Tail >= 0.20)", df_s[(df_s["z_oi"] <= -2.0) & (df_s["vol_mult"] >= 2.0) & (df_s["tail"] >= 0.20)]),
        ("중간 조건 (Z <= -2.5, Vol >= 2.5x, Tail >= 0.30)", df_s[(df_s["z_oi"] <= -2.5) & (df_s["vol_mult"] >= 2.5) & (df_s["tail"] >= 0.30)]),
        ("엄격 조건 (Z <= -3.0, Vol >= 3.0x, Tail >= 0.40)", df_s[(df_s["z_oi"] <= -3.0) & (df_s["vol_mult"] >= 3.0) & (df_s["tail"] >= 0.40)]),
        ("초엄격 조건 (Z <= -3.5, Vol >= 3.5x, Tail >= 0.50)", df_s[(df_s["z_oi"] <= -3.5) & (df_s["vol_mult"] >= 3.5) & (df_s["tail"] >= 0.50)]),
        ("극한 조건 (Z = -4.0, Vol >= 4.0x, Tail >= 0.60)", df_s[(df_s["z_oi"] == -4.0) & (df_s["vol_mult"] >= 4.0) & (df_s["tail"] >= 0.60)]),
    ]
    
    for name, sub in levels:
        n_tot = len(sub)
        n_pos = (sub["net%"] > 0).sum()
        mean_net = sub["net%"].mean()
        mean_ann = sub["annual_n"].mean()
        mean_wr = sub["win_rate%"].mean()
        print(f"  {name:<48} : {n_tot:4d}개 조합 | Net>0: {n_pos:3d}개 ({n_pos/(n_tot+1e-5)*100:4.1f}%) | 평균 Net: {mean_net:+.3f}% | 평균 승률: {mean_wr:.1f}% | 연평균 거래: {mean_ann:.1f}회")

    # Inspect the TOP 10 Short combinations
    print("\n--- [숏(Short) 상위 10개 조합 상세] ---")
    top_s = df_s.sort_values("net%", ascending=False).head(10)
    cols = ["z_oi", "vol_mult", "tail", "exit_rule", "trades", "annual_n", "win_rate%", "gross%", "net%", "plateau_score%", "pos_years", "net_2021", "net_2022", "net_2023H1"]
    print(top_s[cols].to_string(index=False))

    # 3. Long Analysis: Identifying Robust Plateau
    print("\n" + "=" * 115)
    print("[3] 롱(Long) 고원(Plateau) 영역 탐색 및 상위 고원 분석")
    print("=" * 115)
    
    # Filter for robust plateau:
    # 1. plateau_score% >= 70% (at least 70% of neighbors are profitable)
    # 2. pos_years == 3 (all 3 periods profitable: 2021, 2022, 2023H1)
    # 3. annual_n >= 20 (healthy trade frequency)
    plateau_l = df_l[(df_l["plateau_score%"] >= 70.0) & (df_l["pos_years"] == 3) & (df_l["annual_n"] >= 20.0)]
    print(f"\n>> 롱 고원 조건(이웃 70% 이상 흑자 + 3개 연도 전승 + 연 20회 이상) 통과 조합: {len(plateau_l)}개 / 2,160개")
    
    print("\n--- [롱(Long) TOP 10 견고한 고원(Robust Plateau) 조합] ---")
    top_l = plateau_l.sort_values(["net%", "plateau_score%"], ascending=False).head(10)
    print(top_l[cols].to_string(index=False))
    
    # 4. Plateau by Exit Rule comparison
    print("\n--- [롱(Long) 청산 규칙별 고원 형성 현황] ---")
    rule_comp = df_l.groupby("exit_rule").agg({
        "net%": "mean", "win_rate%": "mean", "annual_n": "mean",
        "plateau_score%": "mean"
    }).sort_values("net%", ascending=False)
    print(rule_comp.round(3).to_string())

    print("\n" + "=" * 115)


if __name__ == "__main__":
    analyze_results()

