import { useEffect, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Activity, ArrowUpRight, BatteryCharging, CircleAlert, ClipboardCheck, Radio, Zap } from "lucide-react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { demo, demoData } from "./demo";
import "./styles.css";

type Station = {
  station_id: string; station_type: string; rated_kw: number; site: string;
  status: "online" | "offline"; last_heartbeat: string | null;
};
type Alert = {
  alert_id: number; station_id: string; alert_ts: string; source: "rule" | "model"; alert_type: string; status: string;
};
type AlertSource = Alert["source"] | "all";
type AlertFilterProps = { source: AlertSource; onSourceChange: (source: AlertSource) => void };
const alertSources: Record<AlertSource, string> = { rule: "Rules", model: "Model", all: "All" };

type Summary = {
  stations_total: number; stations_online: number; stations_online_pct: number;
  energy_today_kwh: number; as_of: string | null;
};
type Hour = { hour: string; avg_power_kw: number | null; max_temp_c: number | null; uptime_pct: number };
type Health = { station: Station; series: Hour[]; alerts: Alert[] };
type Quality = {
  status: string; finished_at: string; tests: { name: string; status: string; failures: number | null; message: string | null }[];
  quarantine: Record<string, number>;
};

const number = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });
const timestamp = new Intl.DateTimeFormat("en", {
  timeZone: "UTC", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const hourLabel = new Intl.DateTimeFormat("en", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const formatTime = (value: string | number | null) => value === null ? "—" : timestamp.format(new Date(value)) + " UTC";
const labels: Record<string, string> = {
  silent: "Heartbeat gap", power_drop: "Power drop", overheat: "Overheating", hourly_anomaly: "Hourly anomaly",
  rule: "Rule", model: "Model", missing_station_id: "Missing station ID", invalid_power: "Invalid power",
  "charging_events freshness": "Source freshness",
  accepted_values_stg_events_event_type__heartbeat__session_start__session_end__fault: "Allowed event types",
  accepted_values_stg_events_status__idle__charging__faulted: "Allowed event statuses",
  relationships_stg_events_station_id__station_id__ref_dim_station_: "Station reference integrity",
  not_null_dim_station_station_id: "Station ID present in inventory",
  not_null_stg_events_station_id: "Station ID present on events",
  not_null_stg_events_event_id: "Event ID present",
  unique_dim_station_station_id: "Unique station IDs in inventory",
  unique_stg_events_event_id: "Unique event IDs",
  daily_energy_reconciliation: "Daily energy reconciliation",
  raw_row_reconciliation: "Raw row reconciliation",
  quarantine_rate: "Quarantine rate",
  staging_power_in_range: "Power within rated limits",
};
const label = (value: string) => labels[value] ?? value.replaceAll("_", " ");

async function loadData<T>(path: string, signal: AbortSignal): Promise<T> {
  if (demo) return demoData(demo, path) as T;
  const response = await fetch("/api" + path, { signal });
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Station not found." : "Could not load data from the Station Pulse API.");
  }
  return response.json() as Promise<T>;
}

function useData<T>(path: string) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path });
  useEffect(() => {
    const controller = new AbortController();
    loadData<T>(path, controller.signal)
      .then((data) => setState({ path, data }))
      .catch((error: Error) => {
        if (!controller.signal.aborted) setState({ path, error: error.message });
      });
    return () => controller.abort();
  }, [path]);
  return state.path === path ? state : { path };
}

function Wait({ error }: { error?: string }) {
  return <div className="panel notice" role={error ? "alert" : "status"}>{error ?? "Loading telemetry…"}</div>;
}

function Badge({ children, tone = "" }: { children: ReactNode; tone?: string }) {
  return <span className={"badge " + tone}>{children}</span>;
}

function Metric({ icon, value, name, detail }: { icon: ReactNode; value: string; name: string; detail: string }) {
  return <article className="panel metric"><div className="metric-icon">{icon}</div>
    <p className="metric-name">{name}</p><strong>{value}</strong><p className="muted">{detail}</p>
  </article>;
}

function FilterAlerts({ source, onSourceChange }: AlertFilterProps) {
  return <div className="alert-filter" role="group" aria-label="Alert source">
    <span>Alert source</span>
    <div className="alert-filter-options">
      {(["rule", "model", "all"] as const).map((option) =>
        <button key={option} type="button" aria-pressed={source === option} onClick={() => onSourceChange(option)}>
          {alertSources[option]}
        </button>
      )}
    </div>
  </div>;
}

function alertsForSource(alerts: Alert[], source: AlertSource) {
  return source === "all" ? alerts : alerts.filter((alert) => alert.source === source);
}

function AlertsTable({ alerts, source, local = false }: { alerts: Alert[]; source: AlertSource; local?: boolean }) {
  const [page, setPage] = useState(0);
  const pageSize = 10;
  if (!alerts.length) {
    return <p className="empty">{source === "all" ? "No open alerts." : `No open ${source} alerts.`}</p>;
  }
  return <>
    <div className="table-scroll"><table><thead><tr>
      <th>Alert</th>{!local && <th>Station</th>}<th>Source</th><th>Detected at</th><th>Status</th>
    </tr></thead><tbody>{alerts.slice(page * pageSize, (page + 1) * pageSize).map((alert) =>
      <tr key={alert.alert_id}>
        <td className="emphasis"><span className="alert-dot" />{label(alert.alert_type)}</td>
        {!local && <td><a className="station-link" href={"#/stations/" + alert.station_id}>{alert.station_id}<ArrowUpRight size={13} /></a></td>}
        <td>{label(alert.source)}</td><td>{formatTime(alert.alert_ts)}</td><td><Badge tone="amber">{alert.status}</Badge></td>
      </tr>)}</tbody></table></div>
    {alerts.length > pageSize && <div className="pagination">
      <span>{page * pageSize + 1}–{Math.min((page + 1) * pageSize, alerts.length)} of {number.format(alerts.length)}</span>
      <div><button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
        <button disabled={(page + 1) * pageSize >= alerts.length} onClick={() => setPage(page + 1)}>Next</button></div>
    </div>}
  </>;
}

function SectionTitle({ title, description }: { title: string; description?: string }) {
  return <header className="section-title"><h2>{title}</h2>{description && <p>{description}</p>}</header>;
}

function Overview({ source, onSourceChange }: AlertFilterProps) {
  const summary = useData<Summary>("/metrics/summary");
  const alerts = useData<Alert[]>("/alerts?status=open");
  const data = summary.data;
  const visibleAlerts = alerts.data && alertsForSource(alerts.data, source);
  return <>
    <div className="page-heading"><div><h1>Fleet overview</h1><p>Charging station health and fleet activity.</p></div>
      {data && <span className="as-of"><span /> Telemetry through {formatTime(data.as_of)}</span>}</div>
    {demo && <aside className="demo-callout">
      <div>
        <h2>Overheating at {demo.walkthrough.stationId}</h2>
        <p>The rule flagged this station at {formatTime(demo.walkthrough.alertTs)}. Its temperature peaked at {demo.walkthrough.peakC} °C.</p>
      </div>
      <a href={`#/stations/${demo.walkthrough.stationId}`} onClick={() => onSourceChange("rule")}>
        Inspect overheating <ArrowUpRight size={16} aria-hidden="true" />
      </a>
    </aside>}
    {data ? <section className="metrics" aria-label="Fleet metrics">
      <Metric icon={<Radio size={21} />} name="Stations online" value={number.format(data.stations_online_pct) + "%"} detail={`${data.stations_online} of ${data.stations_total} stations reporting`} />
      <Metric icon={<CircleAlert size={21} />} name="Open alerts"
        value={visibleAlerts ? number.format(visibleAlerts.length) : "—"}
        detail={source === "all" ? "Rule and model detections" : `${label(source)} detections`} />
      <Metric icon={<BatteryCharging size={21} />} name="Energy today" value={number.format(data.energy_today_kwh) + " kWh"} detail="Completed sessions on the latest telemetry day" />
    </section> : <Wait error={summary.error} />}
    <section className="panel">
      <div className="panel-toolbar">
        <SectionTitle title="Open alerts" description="Most recent detections first" />
        <FilterAlerts source={source} onSourceChange={onSourceChange} />
      </div>
      {visibleAlerts ? <AlertsTable key={source} alerts={visibleAlerts} source={source} /> : <Wait error={alerts.error} />}
    </section>
  </>;
}

function StationPicker({ stationId }: { stationId?: string }) {
  const stations = useData<Station[]>("/stations");
  return <label className="station-picker"><span>Station</span>
    <select aria-label="Station" value={stationId ?? ""} disabled={!stations.data}
      onChange={(event) => { window.location.hash = "/stations/" + event.target.value; }}>
      <option value="" disabled>{stations.error ?? (stations.data ? "Choose a station" : "Loading stations…")}</option>
      {stations.data?.map((station) => <option value={station.station_id} key={station.station_id}>
        {station.station_id} · {station.site}
      </option>)}
    </select>
  </label>;
}

function StationChart({ series, alerts, field, title, unit, color, overheatThreshold }: {
  series: Hour[]; alerts: Alert[]; field: "avg_power_kw" | "max_temp_c"; title: string; unit: string;
  color: string; overheatThreshold?: number;
}) {
  const data = series.map((hour) => ({ ...hour, time: Date.parse(hour.hour) }));
  if (!data.length) return <article className="panel"><SectionTitle title={title} /><p className="empty">No telemetry for this station.</p></article>;
  const range = [data[0].time, data[data.length - 1].time + 3_600_000];
  const ticks = data.filter((_, index) => index % 6 === 0).map((hour) => hour.time);
  if (data.length === 24) ticks.push(range[1]);
  const marks = [...new Set(alerts.map((alert) => Date.parse(alert.alert_ts))
    .filter((time) => time >= range[0] && time <= range[1]))];
  return <article className="panel chart"><SectionTitle title={title} description={unit + " · hourly · UTC"} />
    <div className="plot" aria-label={title + " over the last 24 hours"} role="img">
      <ResponsiveContainer width="100%" height={250}><LineChart data={data} margin={{ top: 8, right: 18, bottom: 8, left: -13 }}>
        <CartesianGrid stroke="#e3eae4" vertical={false} />
        <XAxis dataKey="time" type="number" domain={range} ticks={ticks} tickFormatter={(value) => hourLabel.format(value)} minTickGap={25} tickLine={false} axisLine={false} />
        <YAxis width={52} tickLine={false} axisLine={false} />
        <Tooltip labelFormatter={(value: number) => formatTime(value)} formatter={(value: number) => [number.format(value) + " " + unit, title]} />
        {overheatThreshold !== undefined && <ReferenceLine y={overheatThreshold} stroke="#a95331" strokeDasharray="4 4"
          label={{ value: `${overheatThreshold} °C threshold`, position: "insideTopRight", fill: "#8b472a" }} />}
        {marks.map((time) => <ReferenceLine key={time} x={time} stroke="#ae670a" strokeWidth={1.5} strokeDasharray="4 4" />)}
        <Line dataKey={field} stroke={color} strokeWidth={2.5} dot={false} isAnimationActive={false} />
      </LineChart></ResponsiveContainer>
    </div>
    {marks.length > 0 && <p className="chart-key"><span /> Open alert</p>}
  </article>;
}

function StationDetail({ stationId, source, onSourceChange }: { stationId: string } & AlertFilterProps) {
  const health = useData<Health>("/stations/" + encodeURIComponent(stationId) + "/health");
  if (!health.data) return <Wait error={health.error} />;
  const { station, alerts, series } = health.data;
  const visibleAlerts = alertsForSource(alerts, source);
  const walkthrough = demo?.walkthrough.stationId === stationId ? demo.walkthrough : undefined;
  return <>
    {walkthrough && <aside className="demo-callout">
      <div>
        <h2>What the rule saw</h2>
        <p>Two consecutive heartbeats exceeded 60 °C. Compare the alert marker with the {walkthrough.peakC} °C spike below.</p>
      </div>
      <a href="#/quality">View quarantine results <ArrowUpRight size={16} aria-hidden="true" /></a>
    </aside>}
    <div className="panel station-meta"><strong>{station.station_id}</strong>
      <Badge tone={station.status === "online" ? "green" : "amber"}>{station.status}</Badge>
      <span>{station.site}</span><span>{station.station_type} · {station.rated_kw} kW</span>
      <span className="heartbeat">Last heartbeat {formatTime(station.last_heartbeat)}</span>
    </div>
    <div className="station-alert-controls"><FilterAlerts source={source} onSourceChange={onSourceChange} /></div>
    <div className="charts">
      <StationChart series={series} alerts={visibleAlerts} field="avg_power_kw" title="Average power" unit="kW" color="#137a62" />
      <StationChart series={series} alerts={visibleAlerts} field="max_temp_c" title="Peak temperature" unit="°C" color="#a95331"
        overheatThreshold={walkthrough ? 60 : undefined} />
    </div>
    <section className="panel"><SectionTitle title="Open station alerts" />
      <AlertsTable key={source} alerts={visibleAlerts} source={source} local />
    </section>
  </>;
}

function Stations({ id, ...filter }: { id?: string } & AlertFilterProps) {
  return <>
    <div className="page-heading"><div><h1>Station detail</h1><p>Power and temperature over the station’s latest 24 hours.</p></div>
      <StationPicker stationId={id} /></div>
    {id ? <StationDetail key={id} stationId={id} {...filter} /> : <div className="panel notice">Choose a station to view its telemetry.</div>}
  </>;
}

function DataQuality() {
  const quality = useData<Quality | null>("/quality/latest");
  if (quality.data === undefined) return <><h1>Data quality</h1><Wait error={quality.error} /></>;
  const run = quality.data;
  return <>
    <div className="page-heading"><div><h1>Data quality</h1><p>{demo
      ? "Validation and quarantined telemetry from the full 300-station benchmark."
      : "Latest validation results and quarantined telemetry."}</p></div>
      {run && <span className="as-of">Checked {formatTime(run.finished_at)}</span>}</div>
    {run ? <div className="quality-grid">
      <section className="panel"><SectionTitle title="Validation checks" description={`${run.tests.length} checks in the latest run`} />
        <div className="quality-status"><Badge tone={run.status === "pass" ? "green" : "amber"}>{run.status}</Badge></div>
        <div className="table-scroll"><table className="quality-table"><thead><tr><th>Check</th><th>Result</th><th>Failures</th></tr></thead><tbody>
          {run.tests.map((test) => <tr key={test.name}><td title={test.name}>{label(test.name)}</td>
            <td><Badge tone={test.status === "pass" ? "green" : "amber"}>{test.status}</Badge></td>
            <td>{test.failures ?? "—"}</td></tr>)}
        </tbody></table></div>
      </section>
      <section className="panel"><SectionTitle title="Quarantined events" description="Rejected rows by reason" />
        <div className="quarantine-total">{number.format(Object.values(run.quarantine).reduce((a, b) => a + b, 0))}</div>
        <table><thead><tr><th>Reason</th><th>Rows</th></tr></thead><tbody>
          {Object.entries(run.quarantine).sort((a, b) => b[1] - a[1]).map(([reason, count]) =>
            <tr key={reason}><td>{label(reason)}</td><td>{number.format(count)}</td></tr>)}
        </tbody></table>
      </section>
    </div> : <div className="panel notice">No quality runs have been recorded.</div>}
  </>;
}

function App() {
  const [route, setRoute] = useState(window.location.hash.slice(1) || "/");
  const [source, setSource] = useState<AlertSource>("rule");
  useEffect(() => {
    const onHash = () => setRoute(window.location.hash.slice(1) || "/");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const isStation = route === "/stations" || route.startsWith("/stations/");
  const page = route === "/quality" ? "quality" : isStation ? "stations" : "fleet";
  const filter = { source, onSourceChange: setSource };
  return <>
    <header className="topbar"><div className="topbar-inner">
      <a className="brand" href="#/"><span><Zap size={19} fill="currentColor" /></span>Station Pulse</a>
      <nav aria-label="Main navigation">
        <a href="#/" aria-current={page === "fleet" ? "page" : undefined}><Activity size={17} />Overview</a>
        <a href="#/stations" aria-current={page === "stations" ? "page" : undefined}><Radio size={17} />Stations</a>
        <a href="#/quality" aria-current={page === "quality" ? "page" : undefined}><ClipboardCheck size={17} />Data quality</a>
      </nav>
    </div></header>
    <main>
      {demo && <p className="demo-banner"><strong>Benchmark demo</strong> <span>{demo.health.length} of {demo.benchmarkStations} stations · Simulated telemetry</span></p>}
      {page === "quality" ? <DataQuality /> : page === "stations" ? <Stations id={route.split("/")[2]} {...filter} /> : <Overview {...filter} />}
    </main>
  </>;
}

createRoot(document.getElementById("root")!).render(<App />);
