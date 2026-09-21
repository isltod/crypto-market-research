import os
import glob
import pandas as pd

base = r"e:\Devs\crypto_asset_auto_trader\datalake\raw\binance_um"
syms = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT', 'DOGEUSDT', 'ADAUSDT', 'AVAXUSDT', 'DOTUSDT', 'LINKUSDT', 'LTCUSDT', 'NEARUSDT', '1000SHIBUSDT']

print(f"{'Symbol':<14} | {'Klines Start':<19} | {'Metrics Start (Local)':<21} | {'Klines Files':<12} | {'Metrics Files':<12}")
print('-'*85)

for s in syms:
    k_files = sorted(glob.glob(os.path.join(base, 'klines', f'symbol={s}', 'interval=5m', '*.parquet')))
    m_files = sorted(glob.glob(os.path.join(base, 'metrics', f'symbol={s}', '*.parquet')))
    
    k_start = 'None'
    if k_files:
        df_first = pd.read_parquet(k_files[0], columns=['timestamp']).sort_values('timestamp')
        k_start = str(pd.to_datetime(df_first['timestamp'].iloc[0], unit='ms'))
        
    m_start = 'None'
    if m_files:
        df_first_m = pd.read_parquet(m_files[0], columns=['timestamp']).sort_values('timestamp')
        m_start = str(pd.to_datetime(df_first_m['timestamp'].iloc[0], unit='ms'))
        
    k_names = [os.path.basename(f).replace('.parquet', '') for f in k_files]
    m_names = [os.path.basename(f).replace('.parquet', '') for f in m_files]
    
    print(f"{s:<14} | {k_start[:19]:<19} | {m_start[:21]:<21} | {','.join(k_names):<12} | {','.join(m_names):<12}")

