import pandas as pd
from analyze_plateau_long_short import compute_neighborhood_stability

df = pd.read_csv('scratch/train_long_results.csv')
df = compute_neighborhood_stability(df)

t2h = df[df['exit_rule'] == 'Time 2h']
print(f"Time 2h combinations: {len(t2h)}")
pos_cnt = (t2h["net%"] > 0).sum()
print(f"Time 2h Net > 0: {pos_cnt} / {len(t2h)} ({pos_cnt/len(t2h)*100:.1f}%)")
print(f"Time 2h Plateau score >= 80%: {(t2h['plateau_score%'] >= 80).sum()} / {len(t2h)}")
print(f"Time 2h 3-year all positive: {(t2h['pos_years'] == 3).sum()} / {len(t2h)}")

# Check top plateau
core_plateau = t2h[(t2h['plateau_score%'] >= 70) & (t2h['pos_years'] >= 2) & (t2h['net%'] > 0.05)]
print(f"\nCore Plateau in Time 2h (N={len(core_plateau)}):")
cols = ['z_oi', 'vol_mult', 'tail', 'trades', 'annual_n', 'win_rate%', 'gross%', 'net%', 'plateau_score%', 'pos_years', 'net_2021', 'net_2022', 'net_2023H1']
print(core_plateau.sort_values('net%', ascending=False).head(15)[cols].to_string(index=False))

# Also check Time 1h
t1h = df[df['exit_rule'] == 'Time 1h']
core_plateau_1h = t1h[(t1h['plateau_score%'] >= 70) & (t1h['pos_years'] >= 2) & (t1h['net%'] > 0.05)]
print(f"\nCore Plateau in Time 1h (N={len(core_plateau_1h)}):")
print(core_plateau_1h.sort_values('net%', ascending=False).head(15)[cols].to_string(index=False))

