# start_viewer.ps1 — 뷰어 서버를 띄운다 (start_viewer.bat 의 PowerShell 판)
#
#   .bat 은 cmd 가 콘솔 코드페이지(한국어 Windows = CP949)로 읽어 UTF-8 저장 시 한글이 깨진다.
#   PowerShell 7 은 UTF-8 이 기본이라 이 파일은 UTF-8(BOM 포함)로 두면 어느 기기에서도 그대로 보인다.
#   BOM 을 넣는 이유: Windows PowerShell 5.1 은 BOM 이 없으면 UTF-8 을 ANSI 로 읽는다.
#
# 실행: 파일 우클릭 → "PowerShell에서 실행", 또는 start_viewer_ps.bat 더블 클릭,
#       또는 터미널에서  pwsh -ExecutionPolicy Bypass -File start_viewer.ps1

[CmdletBinding()]
param(
    [int]$Port = 3000,          # 기본 포트. 쓰이고 있으면 +1 씩 올려 빈 포트를 찾는다
    [switch]$NoBrowser,         # 브라우저를 열지 않는다
    [switch]$Dev                # nodemon (코드 수정 시 자동 재시작)
)

$ErrorActionPreference = 'Stop'
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Set-Location -LiteralPath $PSScriptRoot

function Write-Step([string]$Text, [string]$Color = 'Gray') { Write-Host $Text -ForegroundColor $Color }

$Host.UI.RawUI.WindowTitle = 'viewer - crypto_asset_auto_trader'
Write-Step '============================================' Cyan
Write-Step '  viewer  -  datalake 캔들 + 실험 산출물' Cyan
Write-Step '============================================' Cyan
Write-Host ''

# 1. Node
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    Write-Step '[오류] Node.js 가 없습니다. https://nodejs.org 에서 24.x 를 설치한 뒤 다시 실행하세요.' Red
    Read-Host '엔터를 누르면 닫습니다'
    exit 1
}
Write-Step "Node $(& node --version)"

# 2. 의존성 — duckdb 는 네이티브 모듈이라 기기마다 새로 받아야 한다 (node_modules 복사 금지)
if (-not (Test-Path 'node_modules\duckdb')) {
    Write-Host ''
    Write-Step '의존성이 없습니다. npm ci 로 설치합니다. 처음 한 번만, 1~3분 걸립니다.' Yellow
    Write-Host ''
    & npm ci
    if ($LASTEXITCODE -ne 0) {
        Write-Step '[오류] npm ci 실패. 인터넷 연결과 Node 버전을 확인하세요.' Red
        Read-Host '엔터를 누르면 닫습니다'
        exit 1
    }
}

# 3. datalake — 없어도 서버는 뜬다 (차트만 빈다)
if (-not (Test-Path '..\datalake\raw\binance_um\klines\symbol=BTCUSDT')) {
    Write-Host ''
    Write-Step '[경고] datalake 에 BTCUSDT 캔들이 없습니다. 뷰어는 뜨지만 차트가 비어 있습니다.' Yellow
    Write-Step '        수집: python platform/data/fetch_archive.py --symbol BTCUSDT --kind klines --interval 1m --start 2020-12-01 --end 2023-07-01' DarkGray
    Write-Host ''
}

# 4. 빈 포트 찾기
function Test-PortBusy([int]$p) {
    try { return [bool](Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction Stop) }
    catch { return $false }        # 연결이 없으면 예외 — 그게 곧 "비어 있다"
}
$try = $Port
while ((Test-PortBusy $try) -and ($try -lt $Port + 10)) {
    Write-Step "포트 $try 이 이미 사용 중입니다." DarkYellow
    $try++
}
if ($try -ne $Port) {
    Write-Step "  (이미 뷰어가 떠 있다면 이 창을 닫고 http://localhost:$Port 을 여세요)" DarkGray
}
$Port = $try
$env:PORT = $Port
$url = "http://localhost:$Port"

# 5. 시작
Write-Host ''
Write-Step "서버를 시작합니다.  $url" Green
Write-Step '이 창을 닫으면 서버가 멈춥니다. (Ctrl+C 로도 멈춥니다)' DarkGray
Write-Host ''

if (-not $NoBrowser) {
    # 서버가 포트를 열 때까지 기다렸다가 브라우저를 연다 (바로 열면 연결 거부 화면이 뜬다)
    $null = Start-Job -ScriptBlock {
        param($p, $u)
        for ($i = 0; $i -lt 60; $i++) {
            Start-Sleep -Milliseconds 250
            try { if (Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction Stop) { Start-Process $u; break } } catch { }
        }
    } -ArgumentList $Port, $url
}

try {
    if ($Dev) { & npm run dev } else { & node server.js }
} finally {
    Get-Job | Where-Object State -ne 'Running' | Remove-Job -Force -ErrorAction SilentlyContinue
    Write-Host ''
    Write-Step '서버가 종료되었습니다.' DarkGray
    if ($Host.Name -eq 'ConsoleHost') { Read-Host '엔터를 누르면 닫습니다' | Out-Null }
}
