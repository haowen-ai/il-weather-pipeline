// Builds a draft deck, slides/draft_deck.pptx, from data/findings.json and the
// Northwestern template's background images in assets/. The final deck,
// illinois_weather_deck.pptx, is exported from Google Slides and is not
// rebuilt by this script.
//
//   python slides/make_data.py      # refresh the numbers (needs the database)
//   cd slides && npm install && npm run build
//
// The deck is 4:3 like the template. Charts are native PowerPoint charts, so
// they stay editable after importing into Google Slides.

const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const HERE = __dirname;
// DECK_OUT writes the draft somewhere else.
const OUT = process.env.DECK_OUT || path.join(HERE, "draft_deck.pptx");
const D = JSON.parse(fs.readFileSync(path.join(HERE, "data", "findings.json"), "utf8"));
const asset = (f) => path.join(HERE, "assets", f);

// ------------------------------------------------------------------ theme
// Northwestern purple dominates; orange is the one contrasting accent.
const THEME = {
	name: "Northwestern Weather",
	headFontFace: "Arial",
	bodyFontFace: "Arial",
	colors: {
		dk1: "1A1A1A", lt1: "FFFFFF", dk2: "401F68", lt2: "EFEBF6",
		accent1: "4E2A84", accent2: "E87722", accent3: "8C8C8C", accent4: "836EAA",
		accent5: "B6ACD1", accent6: "D85820", hlink: "4E2A84", folHlink: "836EAA",
	},
};
const HEX = THEME.colors;
const MUTED = "595959";
const GRID = "E3E0EA";
const CAVEAT_FILL = "FDF1E7";

const pres = new pptxgen();
pres.layout = "LAYOUT_4x3"; // 10 x 7.5 in, like the template
pres.title = "Illinois Weather Pipeline";
pres.subject = "Topics in Data Engineering, Northwestern University, Fall 2026";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;

// ------------------------------------------------------------------ layouts
pres.defineSlideMaster({
	title: "Cover",
	background: { path: asset("bg_cover.jpg") },
	objects: [
		{ placeholder: { options: { name: "title", type: "title", x: 3.55, y: 2.2, w: 6.0, h: 1.9, fontSize: 34,
			bold: true, color: C.text2, valign: "bottom", align: "left", margin: 0 }, text: "" } },
		{ placeholder: { options: { name: "body", type: "body", x: 3.55, y: 4.3, w: 6.0, h: 2.4, fontSize: 16,
			color: C.text1, valign: "top", align: "left", margin: 0 }, text: "" } },
	],
});
pres.defineSlideMaster({
	title: "Content",
	background: { path: asset("bg_content.jpg") },
	slideNumber: { x: 9.05, y: 7.03, w: 0.6, h: 0.3, color: "FFFFFF", fontFace: "Arial", fontSize: 11, align: "center" },
	objects: [
		{ placeholder: { options: { name: "title", type: "title", x: 0.5, y: 0.3, w: 9.0, h: 0.95, fontSize: 24,
			bold: true, color: C.text2, valign: "middle", align: "left", margin: 0 }, text: "" } },
	],
});
pres.defineSlideMaster({
	title: "Purple",
	background: { path: asset("bg_purple.jpg") },
	objects: [
		{ placeholder: { options: { name: "title", type: "title", x: 0.8, y: 1.2, w: 8.4, h: 1.2, fontSize: 40,
			bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
		{ placeholder: { options: { name: "body", type: "body", x: 0.8, y: 2.7, w: 8.4, h: 4.0, fontSize: 18,
			color: C.background1, valign: "top", align: "left", margin: 0 }, text: "" } },
	],
});
pres.defineSlideMaster({
	title: "Closing",
	background: { path: asset("bg_close.jpg") },
	objects: [
		{ placeholder: { options: { name: "title", type: "title", x: 0.6, y: 2.25, w: 8.8, h: 0.9, fontSize: 30,
			bold: true, color: C.text2, valign: "bottom", align: "left", margin: 0 }, text: "" } },
	],
});

// ------------------------------------------------------------------ helpers
const text = (slide, value, opts) => slide.addText(value, { isTextBox: true, fontFace: "Arial", margin: 0, ...opts });

function stat(slide, { x, y, w, value, label, color = C.accent1, size = 40 }) {
	text(slide, value, { x, y, w, h: 0.75, fontSize: size, bold: true, color, valign: "bottom", objectName: `stat ${label}` });
	text(slide, label, { x, y: y + 0.78, w, h: 0.6, fontSize: 14, color: MUTED, valign: "top" });
}

function caveat(slide, { x, y, w, h, body }) {
	slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: CAVEAT_FILL },
		line: { type: "none" }, objectName: "caveat box" });
	text(slide, [{ text: "Caveat: ", options: { bold: true } }, { text: body }],
		{ x: x + 0.18, y, w: w - 0.36, h, fontSize: 14, color: C.text1, valign: "middle", objectName: "caveat text" });
}

// A visible reminder that a teammate owns this slide's content. Remove once they confirm.
function owner(slide, who) {
	slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.5, y: 6.42, w: 9.0, h: 0.38, rectRadius: 0.06,
		fill: { color: HEX.lt2 }, line: { type: "none" }, objectName: "owner tag" });
	text(slide, `DRAFT · ${who} to confirm or replace this slide's content`,
		{ x: 0.65, y: 6.42, w: 8.7, h: 0.38, fontSize: 11, italic: true, color: C.accent1, valign: "middle", objectName: "owner text" });
}

function card(slide, { x, y, w, h, heading, lines }) {
	slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: HEX.lt2 },
		line: { type: "none" }, objectName: `card ${heading}` });
	text(slide, heading, { x: x + 0.25, y: y + 0.18, w: w - 0.5, h: 0.45, fontSize: 18, bold: true, color: C.text2 });
	text(slide, lines.map((l, i) => ({ text: l, options: { bullet: true, breakLine: i < lines.length - 1 } })),
		{ x: x + 0.25, y: y + 0.7, w: w - 0.5, h: h - 0.85, fontSize: 14, color: C.text1, valign: "top", paraSpaceAfter: 6 });
}

const axisText = { catAxisLabelColor: MUTED, valAxisLabelColor: MUTED, catAxisLabelFontFace: "Arial",
	valAxisLabelFontFace: "Arial", catAxisLabelFontSize: 11, valAxisLabelFontSize: 11,
	valGridLine: { color: GRID, size: 0.75 }, catGridLine: { style: "none" }, catAxisLineShow: true,
	valAxisLineShow: false, titleFontFace: "Arial", titleColor: "401F68", titleFontSize: 13,
	legendFontFace: "Arial", legendFontSize: 11, legendColor: MUTED, dataLabelFontFace: "Arial" };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// Every sixth hour labelled, the rest blank: Google Slides ignores catAxisLabelFrequency.
const HOURS = Array.from({ length: 24 }, (_, h) => ({ 0: "12 am", 6: "6 am", 12: "noon", 18: "6 pm" })[h] ?? " ");
const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}`;
const SOURCE = "Open-Meteo.com (CC BY 4.0), ECMWF IFS model output. Complete local days only.";
const source = (slide) => text(slide, `Source: ${SOURCE}`, { x: 0.5, y: 6.5, w: 9.0, h: 0.3, fontSize: 10, color: MUTED });

const F = D.facts;
const sections = { intro: "Opening", pipeline: "The pipeline", findings: "Findings", close: "Demo and close" };

// ------------------------------------------------------------------ 1. cover
pres.addSection({ title: sections.intro });
let s = pres.addSlide({ masterName: "Cover", sectionTitle: sections.intro });
s.addText("Is Chicago really the windiest?", { placeholder: "title" });
s.addText([
	{ text: "Checking Illinois weather claims with a daily data pipeline", options: { breakLine: true } },
	{ text: " ", options: { breakLine: true, fontSize: 10 } },
	{ text: "Hyejin Lee · Teresa Xu · Shihyun Park · Haowen Chen · Hannah Chen", options: { fontSize: 13, color: MUTED, breakLine: true } },
	{ text: "Topics in Data Engineering · Northwestern University · Fall 2026", options: { fontSize: 13, color: MUTED } },
], { placeholder: "body" });
s.addNotes("~0:30. Hannah. We talk about Illinois weather all the time without data: Chicago is the windiest, the lake keeps Evanston cool, downstate is a different climate. We built a pipeline to check those claims. Hand-offs: architecture (Haowen), ingestion (Teresa), SQL (Shihyun), run metrics and quality (Haowen, Hyejin), findings (Hannah), demo (Hyejin).");

// ------------------------------------------------------------------ 2. the data
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.intro });
s.addText("Ten cities, six years, one weather model", { placeholder: "title" });
{
	// A dot map of the cities: north at the top, west at the left.
	const box = { x: 0.6, y: 1.45, w: 3.9, h: 4.85 };
	s.addShape(pres.shapes.ROUNDED_RECTANGLE, { ...box, rectRadius: 0.1, fill: { color: HEX.lt2 }, line: { type: "none" }, objectName: "map panel" });
	const lat = [37.4, 42.6], lon = [-91.7, -87.3];
	const mapH = box.h - 0.5, mapW = mapH * ((lon[1] - lon[0]) * Math.cos((40 * Math.PI) / 180)) / (lat[1] - lat[0]);
	const x0 = box.x + 0.2, y0 = box.y + 0.25;
	const LABEL_DY = { Evanston: -0.3, Chicago: -0.02 };
	for (const c of D.cities) {
		const cx = x0 + ((c.lon - lon[0]) / (lon[1] - lon[0])) * mapW;
		const cy = y0 + ((lat[1] - c.lat) / (lat[1] - lat[0])) * mapH;
		const lake = c.city === "Chicago" || c.city === "Evanston";
		s.addShape(pres.shapes.OVAL, { x: cx - 0.08, y: cy - 0.08, w: 0.16, h: 0.16, fill: { color: lake ? HEX.accent2 : HEX.accent1 },
			line: { color: "FFFFFF", width: 1 }, objectName: `dot ${c.city}` });
		text(s, c.city, { x: cx + 0.13, y: cy + (LABEL_DY[c.city] ?? -0.13), w: 1.2, h: 0.26, fontSize: 11, color: C.text1 });
	}
	text(s, [{ text: "● ", options: { color: HEX.accent2 } }, { text: "lakefront   " }, { text: "● ", options: { color: HEX.accent1 } }, { text: "inland" }],
		{ x: box.x + 0.2, y: box.y + box.h - 0.42, w: 3.5, h: 0.3, fontSize: 11, color: MUTED });
}
stat(s, { x: 4.95, y: 1.35, w: 4.5, value: F.hours.toLocaleString("en-US"), label: `city-hours since ${F.first_day}` });
stat(s, { x: 4.95, y: 2.85, w: 2.1, value: "8", label: "hourly variables" });
stat(s, { x: 7.25, y: 2.85, w: 2.2, value: "3", label: "Open-Meteo endpoints" });
caveat(s, { x: 4.95, y: 4.55, w: 4.55, h: 1.75, body: "this is weather-model output (ECMWF IFS, ~9 km grid), not station readings. Each value describes the grid cell around a city." });
s.addNotes("~1:00. Hannah. Ten cities from Rockford to Carbondale, pairing lakefront Chicago and Evanston with inland cities. Hourly data from 1 January 2021 to today plus a seven-day forecast, no API key. Say the caveat out loud: these are modelled values, so the findings describe the model's grid cells.");

// ------------------------------------------------------------------ 3. architecture
pres.addSection({ title: sections.pipeline });
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.pipeline });
s.addText("One Docker Compose stack, from API to dashboard", { placeholder: "title" });
s.addImage({ path: asset("architecture.png"), x: 0.75, y: 1.35, w: 8.5, h: 8.5 * 1110 / 1944, altText: "Architecture: Open-Meteo API to the weather_pipeline package run by Airflow, into PostgreSQL schemas core, raw, staging, mart, ops, read by the dashboard and notebook", objectName: "architecture diagram" });
owner(s, "Haowen (platform) and Hyejin (lead)");
s.addNotes("~1:00. OWNER: Haowen / Hyejin. Suggested points: three commands to run it (clone, copy .env, docker compose up); Airflow decides when, the weather_pipeline package does the work, so every step also runs from the command line; sample mode replays saved responses with no network. Replace or confirm, then delete the DRAFT tag.");

// ------------------------------------------------------------------ 4. ingestion and SQL
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.pipeline });
s.addText("Raw responses in, one row per city-hour out", { placeholder: "title" });
card(s, { x: 0.5, y: 1.45, w: 4.35, h: 4.75, heading: "Ingestion · Teresa", lines: [
	"Geocoding picks the first match in Illinois, US: “Springfield” returns Missouri first",
	"Requests paced and retried with backoff to stay inside rate limits",
	"Every response stored unchanged in raw.api_responses",
	"Hours under 48 h old are marked provisional and re-read later",
] });
card(s, { x: 5.15, y: 1.45, w: 4.35, h: 4.75, heading: "SQL · Shihyun", lines: [
	"One winner per city-hour: the newest response wins, so reruns never duplicate",
	"Daily marts on local Chicago dates: 23- and 25-hour days at clock changes",
	"A day is complete only with every hour present and none provisional",
	`${F.days.toLocaleString("en-US")} daily rows; ${F.complete_days.toLocaleString("en-US")} complete`,
] });
owner(s, "Teresa (ingestion) and Shihyun (SQL)");
s.addNotes("~1:15. OWNERS: Teresa (left card), Shihyun (right card). Bullets are drafted from the Technical Design; edit freely. Good story to tell: the Springfield geocoding trap, and why a daylight-saving day has 23 or 25 hours.");

// ------------------------------------------------------------------ 5. run metrics and quality
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.pipeline });
s.addText("Every run measures itself", { placeholder: "title" });
s.addImage({ path: asset("dag.png"), x: 0.5, y: 1.4, w: 9.0, h: 9.0 * 378 / 1996, altText: "DAG task order: start_run, sync_locations, extract_archive per city, extract_forecast, transform, run_quality_checks, finish_run", objectName: "DAG diagram" });
stat(s, { x: 0.5, y: 3.35, w: 2.1, value: `${F.backfill_s} s`, label: "full backfill, 2021 to today" });
stat(s, { x: 2.8, y: 3.35, w: 2.1, value: `${F.scheduled_s} s`, label: "daily run, last 14 days" });
stat(s, { x: 5.1, y: 3.35, w: 2.1, value: `${F.backfill_api_calls}`, label: "API calls for the backfill" });
stat(s, { x: 7.4, y: 3.35, w: 2.1, value: `${F.db_mb} MB`, label: "whole database" });
text(s, "Run and task timings, rows and API calls go to the ops schema on every run, failed or not. Quality-check results will land in ops.dq_results.",
	{ x: 0.5, y: 5.2, w: 9.0, h: 0.8, fontSize: 14, color: C.text1 });
owner(s, "Haowen (DAG, metrics) and Hyejin (quality checks)");
s.addNotes("~1:15. OWNERS: Haowen / Hyejin. Numbers are from ops.pipeline_runs and ops.task_metrics of the current runs. Points: one DAG for daily and backfill runs; finish_run is downstream of every task so a failed run is still recorded; two extractions at a time. Hyejin: status of the quality checks (11 designed; the step currently records nothing).");

// ------------------------------------------------------------------ 6. Q1
pres.addSection({ title: sections.findings });
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.findings });
s.addText(`Carbondale is ${Math.round(D.q1.winter)}°F warmer than Rockford in winter, only ${Math.round(D.q1.summer)}°F in summer`, { placeholder: "title" });
s.addChart(pres.charts.LINE, [{ name: "Carbondale minus Rockford", labels: MONTHS, values: D.q1.months }], {
	x: 0.4, y: 1.35, w: 6.1, h: 4.9, ...axisText, chartColors: [HEX.accent1], lineSize: 3, lineDataSymbol: "circle",
	lineDataSymbolSize: 7, showLegend: false, showTitle: true, title: "Carbondale minus Rockford, daily mean (°F)",
	valAxisMinVal: 0, valAxisMaxVal: 14, valAxisMajorUnit: 2, objectName: "Q1 chart",
});
stat(s, { x: 6.85, y: 1.6, w: 2.7, value: `${D.q1.winter.toFixed(1)}°F`, label: "winter gap (Dec–Feb)" });
stat(s, { x: 6.85, y: 3.1, w: 2.7, value: `${D.q1.summer.toFixed(1)}°F`, label: "summer gap (Jun–Aug)", color: C.accent2 });
text(s, "Winter's gap is larger in every year on record.", { x: 6.85, y: 4.65, w: 2.7, h: 0.9, fontSize: 14, color: C.text1 });
source(s);
s.addNotes("~0:50. Hannah. Rockford and Carbondale are about 500 km apart. The difference is more than twice as large in winter, and Rockford is warmer on fewer than 1% of winter days.");

// ------------------------------------------------------------------ 7. Q2
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.findings });
s.addText("Lakefront cells run cooler on summer afternoons, milder on winter nights", { placeholder: "title" });
for (const [i, season] of ["summer", "winter"].entries()) {
	const q = D.q2[season];
	const label = season === "summer" ? "Summer afternoons (Jun–Aug, noon–6 pm)" : "Winter nights (Dec–Feb, midnight–6 am)";
	s.addChart(pres.charts.LINE, ["Chicago", "Evanston", "Moline"].map((c) => ({ name: c === "Moline" ? "Moline (inland)" : c, labels: HOURS, values: q[c] })), {
		x: 0.4 + i * 4.65, y: 1.35, w: 4.55, h: 3.55, ...axisText, chartColors: [HEX.accent1, HEX.accent2, HEX.accent3],
		lineSize: 2, lineDataSymbol: "none", lineDash: ["solid", "solid", "dash"], catAxisLabelRotate: 0,
		showTitle: true, title: `${label}: Chicago ${signed(q.window.Chicago)}°F, Evanston ${signed(q.window.Evanston)}°F`,
		titleFontSize: 11, showLegend: i === 1, legendPos: "b", valAxisMinVal: -4, valAxisMaxVal: 4, valAxisMajorUnit: 2,
		valAxisTitle: "°F vs Rockford, same hour", showValAxisTitle: i === 0, valAxisTitleFontSize: 10, valAxisTitleColor: MUTED,
		objectName: `Q2 ${season} chart`,
	});
}
caveat(s, { x: 0.5, y: 5.05, w: 9.0, h: 1.25, body: "this shows a difference, not that the lake causes it. Chicago and Evanston also differ from Rockford in urban density and elevation (about 180 m against 218 m), and Evanston's model cell is 8 km west of the city." });
s.addNotes("~1:00. Hannah. The gap flips sign around 10 am in summer, which looks like a lake breeze, and Moline (inland, further south) never dips. But read the caveat: the lake is not the only difference between these places.");

// ------------------------------------------------------------------ 8. Q3 + Q4
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.findings });
s.addText("Chicago's model cell was windiest through 2024, then the lead vanished", { placeholder: "title" });
{
	// Horizontal bars draw the first category at the bottom, and Google Slides ignores a reversed
	// axis, so the order is reversed here to put the windiest city on top in both apps.
	const order = [...D.q3.order].reverse(), mph = [...D.q3.mph].reverse();
	const isChicago = order.map((c) => c === "Chicago");
	s.addChart(pres.charts.BAR, [
		{ name: "Chicago", labels: order, values: mph.map((v, i) => (isChicago[i] ? v : 0)) },
		{ name: "Other cities", labels: order, values: mph.map((v, i) => (isChicago[i] ? 0 : v)) },
	], {
		x: 0.4, y: 1.35, w: 5.4, h: 4.3, barDir: "bar", barGrouping: "clustered", barOverlapPct: 100, ...axisText,
		chartColors: [HEX.accent1, "C9C2DA"], valAxisMinVal: 0, valAxisMaxVal: 11,
		showLegend: false, showTitle: true, title: `Average wind speed, ${F.first_day.slice(3)}–${F.last_day.slice(3)} (mph)`, showValue: true,
		dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0;;;", dataLabelColor: MUTED, dataLabelFontSize: 10,
		catAxisLabelFontSize: 11, valAxisHidden: true, valGridLine: { style: "none" }, barGapWidthPct: 45, objectName: "Q3 chart",
	});
}
// Chicago's lead comes from before November 2024; see section 3 of the notebook.
caveat(s, { x: 0.5, y: 5.75, w: 9.0, h: 0.6, body: "Chicago's wind dropped ~3 mph in Nov 2024, far more than any other city (none moved more than 1 mph): likely a change in the model data, not the weather." });
stat(s, { x: 6.2, y: 1.5, w: 3.3, value: `${signed(D.q4.winter_all)}°F`, label: "feels-like gap on winter days, ten-city average, at almost any hour" });
stat(s, { x: 6.2, y: 3.2, w: 3.3, value: `${signed(D.q4.summer_city_value)}°F`, label: `humid summer afternoons in ${D.q4.summer_city}`, color: C.accent2 });
text(s, "Winter has the wider gap, not summer.", { x: 6.2, y: 4.85, w: 3.3, h: 0.6, fontSize: 14, color: C.text1 });
source(s);
{
	const mph = Object.fromEntries(D.q3.order.map((c, i) => [c, D.q3.mph_2dp[i]]));
	const second = D.q3.order[1];
	s.addNotes(`~0:35. Hannah. Is Chicago the windiest? Averaged over all six years, yes: ${mph.Chicago} mph against ${second}'s ${mph[second]}. But the lead disappears after November 2024. Chicago's wind dropped about 3 mph within a week while no other city moved more than about a mile an hour, which may be a model update rather than the weather. So we don't claim Chicago is windiest. The feels-like gap holds everywhere: in winter, wind makes it feel about 8 to 9 degrees colder; summer humidity adds at most 6. Winter has the wider gap.`);
}

// ------------------------------------------------------------------ 9. Q5
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.findings });
s.addText("Evanston is wettest March–October; snow fades going south", { placeholder: "title" });
{
	const E = D.q5_evanston;
	const LIGHT = "C9C2DA";
	// Two series overlapped 100% give each bar its own colour, as on the wind chart.
	const warm = MONTHS.map((_, i) => i >= 2 && i <= 9);
	const months = E.months_in.map((v) => Math.round(v * 10) / 10);
	s.addChart(pres.charts.BAR, [
		{ name: "March–October", labels: MONTHS.map((m) => m[0]), values: months.map((v, i) => (warm[i] ? v : 0)) },
		{ name: "November–February", labels: MONTHS.map((m) => m[0]), values: months.map((v, i) => (warm[i] ? 0 : v)) },
	], {
		x: 0.4, y: 1.35, w: 5.5, h: 2.45, barDir: "col", barGrouping: "clustered", barOverlapPct: 100, ...axisText,
		chartColors: [HEX.accent1, LIGHT], valAxisMinVal: 0, valAxisMaxVal: 5, valAxisMajorUnit: 1,
		showLegend: false, showTitle: true, titleFontSize: 11,
		title: "Evanston, inches per month (purple: March–October)",
		showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0;;;", dataLabelColor: MUTED, dataLabelFontSize: 9,
		valAxisHidden: true, valGridLine: { style: "none" }, barGapWidthPct: 35, objectName: "Q5 Evanston months chart",
	});
	const odd = E.hours_in.map((_, h) => E.top_hours.includes(h));
	const hours = E.hours_in.map((v) => Math.round(v * 10000) / 10000);
	s.addChart(pres.charts.BAR, [
		{ name: "Hour", labels: HOURS, values: hours.map((v, h) => (odd[h] ? 0 : v)) },
		{ name: "Likely artifact", labels: HOURS, values: hours.map((v, h) => (odd[h] ? v : 0)) },
	], {
		x: 0.4, y: 3.9, w: 5.5, h: 2.5, barDir: "col", barGrouping: "clustered", barOverlapPct: 100, ...axisText,
		chartColors: [HEX.accent1, HEX.accent2], valAxisMinVal: 0, valAxisMaxVal: 0.008, valAxisMajorUnit: 0.002,
		valAxisLabelFormatCode: "0.000", catAxisLabelRotate: 0, showLegend: false, showTitle: true, titleFontSize: 11,
		title: "Evanston, inches per local hour (orange: likely artifact)",
		barGapWidthPct: 30, objectName: "Q5 Evanston hours chart",
	});
	// Reversed for the same reason as the wind chart: north ends up on top.
	s.addChart(pres.charts.BAR, [{ name: "Snowfall per season", labels: [...D.q5.order].reverse(), values: [...D.q5.snow_in].reverse().map(Math.round) }], {
		x: 6.1, y: 1.35, w: 3.5, h: 5.05, barDir: "bar", ...axisText, chartColors: [HEX.accent1],
		valAxisMinVal: 0, showLegend: false, showTitle: true, titleFontSize: 11, title: "Snowfall per season (in)",
		showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0", dataLabelColor: MUTED, dataLabelFontSize: 10,
		valAxisHidden: true, valGridLine: { style: "none" }, barGapWidthPct: 45, objectName: "Q5 snowfall chart",
	});
	source(s);
	const list = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);
	const snow = Object.fromEntries(D.q5.order.map((c, i) => [c, Math.round(D.q5.snow_in[i])]));
	s.addNotes(`~0:40. Hannah. Here we feature Evanston. March to October averages ${E.warm_in} inches a month, November to February ${E.cold_in}, about ${E.ratio} times as much, and that held in all ${E.years} years. By hour there's no reliable peak: the two orange bars jump within a single hour at the same UTC time, mostly in the lakefront cells, so they're likely a model artifact. Snowfall drops from about ${snow.Rockford} inches a season at Rockford to ${snow.Carbondale} at Carbondale. Other cities checked: ${list(E.similar_months)} share Evanston's monthly pattern; only ${list(E.similar_hours)} shares the hourly one.`);
}

// ------------------------------------------------------------------ 10. Q6
s = pres.addSlide({ masterName: "Content", sectionTitle: sections.findings });
{
	const rows = D.q6_city;
	const counts = rows.reduce((m, r) => ({ ...m, [r.date]: (m[r.date] || 0) + 1 }), {});
	const [mainDate, mainCount] = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
	s.addText(`Each city's most unusual temperature day: ${mainDate} in ${mainCount} of ${rows.length} cities`, { placeholder: "title" });
	// Reversed so the northernmost city is on top in both PowerPoint and Google Slides.
	const order = [...rows].reverse();
	const colder = order.map((r) => Math.round(-r.departure));
	const isMain = order.map((r) => r.date === mainDate);
	const others = [...new Set(rows.filter((r) => r.date !== mainDate).map((r) => r.date))];
	s.addChart(pres.charts.BAR, [
		{ name: mainDate, labels: order.map((r) => r.city), values: colder.map((v, i) => (isMain[i] ? v : 0)) },
		{ name: others.join(", "), labels: order.map((r) => r.city), values: colder.map((v, i) => (isMain[i] ? 0 : v)) },
	], {
		x: 0.4, y: 1.35, w: 5.4, h: 4.95, barDir: "bar", barGrouping: "clustered", barOverlapPct: 100, ...axisText,
		chartColors: [HEX.accent1, HEX.accent2], valAxisMinVal: 0, valAxisMaxVal: 45,
		showLegend: true, legendPos: "b", showTitle: true, titleFontSize: 11,
		title: "°F below usual on each city's most unusual day",
		showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0;;;", dataLabelColor: MUTED, dataLabelFontSize: 10,
		valAxisHidden: true, valGridLine: { style: "none" }, barGapWidthPct: 45, objectName: "Q6 chart",
	});
	const top = D.q6[0];
	stat(s, { x: 6.2, y: 1.4, w: 3.3, value: `${Math.round(Math.abs(top.departure))}°F colder`, size: 32, label: `than usual on ${top.date}: the coldest day for the date in ${top.cities} of 10 cities` });
	caveat(s, { x: 6.2, y: 3.35, w: 3.3, h: 2.15, body: "“usual” means the 2021–present average for that time of year, not a 30-year climate normal. Six years is too short for a normal." });
	text(s, "Each day ranked against the same city's days within ±15 days of the date, all years.", { x: 6.2, y: 5.65, w: 3.3, h: 0.6, fontSize: 11, color: MUTED });
	source(s);
	const other = rows.filter((r) => r.date !== mainDate);
	s.addNotes(`~0:40. Hannah. We ranked every day against the same city's days within 15 days of that date, across all six years. For temperature, ${mainDate}, the pre-Christmas arctic blast, was the most unusual day in ${mainCount} of ${rows.length} cities, about ${Math.round(Math.abs(top.departure))} degrees colder than usual. ${other.map((r) => r.city).join(" and ")} peaked on ${others.join(", ")}, though ${mainDate} was still the coldest for its date there too. Remember: usual means the 2021-to-now average, not a 30-year normal.`);
}

// ------------------------------------------------------------------ 10. demo
pres.addSection({ title: sections.close });
s = pres.addSlide({ masterName: "Purple", sectionTitle: sections.close });
s.addText("Live demo", { placeholder: "title" });
s.addText([
	{ text: "Explore: any city, variable and date range; provisional hours drawn lighter", options: { bullet: true, breakLine: true } },
	{ text: "Compare: north to south, and lakefront against inland", options: { bullet: true, breakLine: true } },
	{ text: "Forecast: the next seven days", options: { bullet: true, breakLine: true } },
	{ text: "Pipeline health: every run, timed and counted", options: { bullet: true, breakLine: true } },
	{ text: " ", options: { breakLine: true } },
	{ text: "localhost:8501 · Hyejin", options: { fontSize: 14, italic: true } },
], { placeholder: "body", paraSpaceAfter: 8 });
s.addNotes("~2:30. Hyejin (per TEAM_ROLES). Suggested path: Explore with the last 3 days (point out the dotted provisional hours) > Compare > Lakefront vs inland (caveat box) > Pipeline health > backfill run timeline. Have the stack running before the talk; fall back to screenshots if the network or Docker misbehaves.");

// ------------------------------------------------------------------ 11. close
s = pres.addSlide({ masterName: "Closing", sectionTitle: sections.close });
s.addText("What we learned", { placeholder: "title" });
s.addText([
	{ text: "Keep the raw responses and rebuild everything else in SQL: reruns become safe", options: { bullet: true, breakLine: true } },
	{ text: "Six years of model data answers “compared with what” better than “how rare”", options: { bullet: true, breakLine: true } },
	{ text: "A caveat belongs on the chart, not in a footnote", options: { bullet: true } },
], { x: 0.6, y: 3.35, w: 8.8, h: 2.2, isTextBox: true, fontFace: "Arial", fontSize: 18, color: C.text1, margin: 0, valign: "top", paraSpaceAfter: 10 });
text(s, "Questions?", { x: 0.6, y: 5.85, w: 8.8, h: 0.6, fontSize: 24, bold: true, color: C.accent1 });
s.addNotes("~0:50. Hannah, with any team additions. Draft takeaways; swap in whatever the team found most surprising.");

// ------------------------------------------------------------------ write, then set theme colors
function applyTheme(file, theme) {
	const JSZip = require(require.resolve("jszip", { paths: [require.resolve("pptxgenjs")] }));
	return JSZip.loadAsync(fs.readFileSync(file)).then(async (zip) => {
		const part = "ppt/theme/theme1.xml";
		const xml = await zip.file(part).async("string");
		const slots = ["dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"];
		const scheme = `<a:clrScheme name="${theme.name}">` +
			slots.map((k) => `<a:${k}><a:srgbClr val="${theme.colors[k]}"/></a:${k}>`).join("") + "</a:clrScheme>";
		const next = xml.replace(/<a:clrScheme name="[^"]*">[\s\S]*?<\/a:clrScheme>/, scheme);
		if (next === xml) throw new Error("No colour scheme found in the theme part.");
		zip.file(part, next);

		// pptxgenjs writes category labels as a multi-level reference, which Google Slides cannot
		// read (it shows 1, 2, 3...). Rewrite them as the ordinary single-level string reference.
		for (const name of Object.keys(zip.files).filter((n) => /^ppt\/charts\/chart\d+\.xml$/.test(n))) {
			const chart = await zip.file(name).async("string");
			zip.file(name, chart.replace(/<c:cat>([\s\S]*?)<\/c:cat>/g, (block) => block
				.replace(/multiLvlStrRef>/g, "strRef>").replace(/multiLvlStrCache>/g, "strCache>")
				.replace(/<\/?c:lvl>/g, "")));
		}

		// Hour axes have 24 narrow slots, so PowerPoint tilts their labels. Keep every category axis
		// horizontal; the blank hour labels leave room for the four that are shown.
		for (const name of Object.keys(zip.files).filter((n) => /^ppt\/charts\/chart\d+\.xml$/.test(n))) {
			const chart = await zip.file(name).async("string");
			zip.file(name, chart.replace(/(<c:catAx>[\s\S]*?<c:txPr>\s*)<a:bodyPr\/>/g, '$1<a:bodyPr rot="0" vert="horz"/>'));
		}

		// pptxgenjs writes a per-series lineDash array as one invalid value; give each series its own.
		for (const name of Object.keys(zip.files).filter((n) => /^ppt\/charts\/chart\d+\.xml$/.test(n))) {
			const chart = await zip.file(name).async("string");
			let i = 0;
			zip.file(name, chart.replace(/<a:prstDash val="([a-zA-Z]+(?:,[a-zA-Z]+)+)"\/>/g,
				(_, list) => `<a:prstDash val="${list.split(",")[i++ % list.split(",").length]}"/>`));
		}

		// Copy files only: folder entries in the zip can stop cloud services (Google Slides) opening it.
		const clean = new JSZip();
		for (const [name, entry] of Object.entries(zip.files)) {
			if (!entry.dir) clean.file(name, await entry.async("nodebuffer"), { createFolders: false });
		}
		fs.writeFileSync(file, await clean.generateAsync({ type: "nodebuffer", compression: "DEFLATE" }));
	});
}

pres.writeFile({ fileName: OUT })
	.then(() => applyTheme(OUT, THEME))
	.then(() => console.log(`Wrote ${path.relative(process.cwd(), OUT)}`));
