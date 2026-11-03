export type Timeframe = "1m" | "15m" | "1h" | "1d";
export type Freshness = "polled" | "stale" | "market_closed" | "unavailable" | "demo";
export type SignalLabel = "STRONG BUY" | "BUY" | "WATCH" | "HOLD" | "SELL" | "STRONG SELL";
export const BUY_LABELS: SignalLabel[] = ["STRONG BUY", "BUY"];
export const SELL_LABELS: SignalLabel[] = ["STRONG SELL", "SELL"];

export interface Instrument {
  symbol: string;
  name: string;
  exchange: string;
  segment: string;
  instrument_key: string;
  isin: string | null;
  sector: string | null;
  kind: "equity" | "index";
}

export interface Quote {
  instrument_key: string;
  symbol: string;
  last_price: number;
  change: number | null;
  change_pct: number | null;
  open: number | null;
  high: number | null;
  low: number | null;
  prev_close: number | null;
  volume: number | null;
  last_trade_time: string | null;
  fetched_at: string;
  freshness: Freshness;
  source: "upstox" | "demo";
}

export interface Evidence {
  factor: string;
  weight: number;
  score: number;
  detail: string;
}

export interface Scenario {
  direction: "long" | "short";
  entry_low: number;
  entry_high: number;
  target: number;
  stop_loss: number;
  target2?: number;
  risk_reward: number;
  target_capped_by: string | null;
  basis: string;
}

export interface Factor {
  key: "regime" | "trend" | "momentum" | "volume" | "breakout" | "news";
  name: string;
  points: number;
  max: number;
  detail: string;
  available: boolean;
}

export interface Signal {
  status: "ok" | "no_trade";
  signal: SignalLabel | null;
  /** Confirmation score 0-100: signal strength, not accuracy. */
  score: number | null;
  actionable?: boolean;
  stock_strength?: number | null;
  factors?: Factor[];
  regime?: { label: string; vix: number | null; high_vix: boolean };
  model_probability?: number | null;
  no_trade_reasons: string[];
  evidence: Evidence[];
  risks: string[];
  scenario: Scenario | null;
  levels: { support?: number | null; resistance?: number | null; atr?: number | null };
  bars: number;
  last_candle_time?: string;
  method?: string;
}

export type Snapshot = Record<string, number | null>;

export interface Analysis {
  signal: Signal;
  snapshot: Snapshot;
  last_close?: number;
  history?: SignalHistory;
}

export interface ScanRow {
  instrument: Instrument;
  quote: Quote | null;
  analysis: Analysis | null;
  error: string | null;
}

export interface ScanResult {
  timeframe: Timeframe;
  generated_at: string;
  source: "upstox" | "demo";
  scanned: number;
  unresolved_symbols: string[];
  quotes_error: string | null;
  counts: Record<string, number>;
  sector_strength: { sector: string; avg_score: number; count: number }[];
  rows: ScanRow[];
}

export interface Health {
  status: string;
  data_mode: "demo" | "upstox";
  provider: string;
  upstox: { authenticated: boolean; source: string; expires_at: string | null; invalid_reason: string | null } | null;
  upstox_configured: boolean;
  cache: string;
  nvidia_configured: boolean;
  nvidia_model: string;
  session: "open" | "closed" | "pre_open";
  server_time: string;
  quote_poll_seconds: number;
  alerts: {
    enabled: boolean;
    telegram: boolean;
    move_levels: number[];
    fast_move_pct: number;
    fast_window_minutes: number;
    signal_timeframe: Timeframe;
  };
}

export interface CandleData {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface Point {
  time: string;
  value: number;
}

export interface StockDetail extends Analysis {
  instrument: Instrument;
  timeframe: Timeframe;
  source: "upstox" | "demo";
  quote: Quote | null;
  generated_at: string;
  model_outlook: { status: string; message: string };
  news: { status: string; message: string };
  candles: CandleData[];
  forming_candle?: CandleData | null;
  series: Record<string, Point[]>;
  oscillators: Record<string, Point[]>;
}

export interface Explanation {
  status: "ok";
  text: string;
  model: string;
  generated_at: string;
  unverified_numbers: string[];
  cached: boolean;
}

export interface SideStats {
  count: number;
  wins: number;
  win_rate: number | null;
  avg_return_pct: number | null;
}

export interface SignalMarker {
  time: string;
  side: "buy" | "sell";
  price: number;
  score: number;
  forward_return_pct: number | null;
  outcome: "win" | "loss" | null;
}

export interface SignalHistory {
  horizon_bars: number;
  horizon_label: string;
  buy: SideStats;
  sell: SideStats;
  base_rate_up_pct: number | null;
  period_start: string | null;
  period_end: string;
  notes: string;
  markers?: SignalMarker[];
  trades?: { buy: TradeStats; sell: TradeStats; rules: string; shorts_simulated?: boolean };
  open_trade?: OpenTrade | null;
  latest_exit?: ClosedTrade | null;
  /** Signal on the latest candle that was not taken because the live signal is NO TRADE. */
  skipped_entry?: { side: "buy" | "sell"; time: string; reasons: string[] } | null;
  exits?: ClosedTrade[];
  /** BUY/SELL setups rejected by a NO TRADE gate (shown faded on the chart). */
  blocked_markers?: BlockedMarker[];
}

export interface BlockedMarker {
  time: string;
  side: "buy" | "sell";
  score: number;
  reasons: string[];
}

export interface TradeStats {
  count: number;
  wins: number;
  win_rate: number | null;
  avg_pnl_pct: number | null;
  total_pnl_pct: number | null;
}

interface TradeBase {
  side: "buy" | "sell";
  entry_time: string;
  entry_price: number;
  stop: number;
  target: number;
  target2?: number;
  half_booked?: boolean;
  bars_held: number;
  pnl_pct: number;
}

export interface ClosedTrade extends TradeBase {
  exit_time: string;
  exit_price: number;
  reason: "stop" | "breakeven" | "target" | "reversal" | "opposite" | "signal" | "eod";
  reason_text: string;
}

export interface OpenTrade extends TradeBase {
  last_close: number;
  status: "holding" | "weakening";
  warnings: string[];
  /** Stop has been moved to the entry price (trade was 1 ATR in profit). */
  breakeven: boolean;
}

export interface TrackRecord extends SideStats {
  horizon_label: string;
  base_rate_pct: number | null;
}

export interface TodayItem {
  instrument: Instrument;
  quote: Quote | null;
  last_close: number | null;
  daily_signal: SignalLabel;
  daily_score: number;
  intraday_signal: SignalLabel | null;
  intraday_score: number | null;
  combined_score: number;
  factors: Factor[];
  no_trade_reasons: string[];
  scenario: Scenario | null;
  risks: string[];
  track_record: TrackRecord;
  trades: BacktestMetrics;
}

export interface Regime {
  status: "ok" | "unavailable";
  regime?: "BULLISH" | "BEARISH" | "NEUTRAL";
  score_b?: number;
  nifty_close?: number;
  nifty_ema50?: number;
  nifty_ema200?: number;
  vix?: number | null;
  high_vix?: boolean;
  as_of?: string;
}

export interface TodayResult {
  generated_at: string;
  source: "upstox" | "demo";
  session: "open" | "closed" | "pre_open";
  considered: number;
  regime: Regime;
  upside: TodayItem[];
  downside: TodayItem[];
  blocked: TodayItem[];
  method: string;
}

export interface BacktestMetrics {
  count: number;
  wins: number;
  win_rate: number | null;
  avg_pnl_pct: number | null;
  avg_win_pct: number | null;
  avg_loss_pct: number | null;
  profit_factor: number | null;
  expectancy_pct: number | null;
  total_pnl_pct: number | null;
  max_drawdown_pct: number | null;
  avg_bars: number | null;
}

export interface BacktestFold {
  fold: number;
  train_window: [string, string];
  test_window: [string, string];
  chosen_params: { buy: number; rvol_strong: number; adx_min: number };
  train_expectancy_pct: number | null;
  test: BacktestMetrics;
}

export interface BacktestResult {
  strategy: string;
  timeframe: Timeframe;
  generated_at: string;
  source: string;
  universe: string[];
  period: [string, string] | null;
  cost_round_trip_pct: number;
  walk_forward: {
    folds: BacktestFold[];
    out_of_sample: BacktestMetrics;
    out_of_sample_by_side: { buy: BacktestMetrics; sell: BacktestMetrics };
    default_params_same_period: BacktestMetrics;
    in_sample_default_full_period: BacktestMetrics;
  };
  per_symbol: Record<string, BacktestMetrics>;
  equity_curve: { time: string; equity_pct: number }[];
  caveats: string[];
}

export interface BacktestResponse {
  timeframe: Timeframe;
  job: { status: "running" | "done" | "error"; message?: string; started_at?: string } | null;
  result: BacktestResult | null;
}

export interface Alert {
  id: number;
  time: string;
  kind: "signal" | "level" | "fast" | "auth";
  direction: "up" | "down" | "system";
  symbol: string | null;
  title: string;
  message: string;
  price: number | null;
  change_pct: number | null;
  source: "upstox" | "demo";
}

export interface MoverRow {
  symbol: string;
  name?: string;
  price: number;
  change_pct: number;
  minutes?: number;
}

export interface Movers {
  session: string;
  gainers: MoverRow[];
  losers: MoverRow[];
  fast: MoverRow[];
  fast_window_minutes: number;
}

export interface MarketRow {
  symbol: string;
  name: string;
  price: number;
  change: number | null;
  change_pct: number | null;
  open: number | null;
  high: number | null;
  low: number | null;
  prev_close: number | null;
  volume: number;
  value_cr: number;
  freshness: Freshness;
}

export interface MarketSnapshot {
  generated_at: string;
  session: "open" | "closed" | "pre_open";
  source: "upstox" | "demo";
  listed: number;
  quoted: number;
  advancing: number;
  declining: number;
  unchanged: number;
  rows: MarketRow[];
}
