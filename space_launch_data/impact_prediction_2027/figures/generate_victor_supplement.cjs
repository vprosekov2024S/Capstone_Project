/**
 * Generates updated 1-, 3-, and 5-year Vandenberg scenario figures (2027-2031)
 * and verification CSVs comparing legacy vs. updated per-launch impact inputs.
 * These outputs are literature/team-assumption scenario estimates, not observed
 * Vandenberg causal effects.
 */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const sharp = require("sharp");

// Horizon years, displayed milestone years, and scenario names.
const years = [2027, 2028, 2029, 2030, 2031];
const displayYears = [2027, 2029, 2031];
const cases = ["Low", "Middle", "High"];
// Legacy launch cadence matrix (2027-2031) and updated linear start->end cadence endpoints.
const legacy = [[82,91,100],[82,100,110],[82,100,120],[82,100,130],[82,100,140]];
const start = [82,91,100];
const end = [82,100,120];
// Linearly interpolate annual Falcon launch counts across the 5-year horizon (4 intervals).
const planned = years.map((year, i) => start.map((n, c) => Math.round(n + (end[c] - n) * i / 4)));

/**
 * Compute annual modeled flights and extra detour distance across years and scenarios.
 * @param {number[][]} paths Annual launch counts indexed by [yearIndex][scenarioIndex].
 * @param {number[]} rates Assumed affected flight instances per launch per scenario.
 * @param {number[]} km Assumed extra distance (km) per rerouted flight per scenario.
 */
function calculate(paths, rates, km) {
  return years.flatMap((year, i) => cases.map((scenario, c) => {
    // Compound 1.8% annual commercial traffic growth relative to the 2026 baseline.
    const traffic = 1.018 ** (i + 1);
    const flights = paths[i][c] * rates[c] * traffic;
    return {year, scenario, launches: paths[i][c], traffic, rate: rates[c], km: km[c], flights, distance: flights * km[c]};
  }));
}

/**
 * Aggregate scenario rows at display milestone years (single-year or cumulative total).
 * @param {object[]} rows Scenario rows returned by calculate().
 * @param {boolean} cumulative When true, sum all years up through each display year.
 */
function aggregate(rows, cumulative) {
  return displayYears.flatMap(year => cases.map(scenario => {
    const selected = rows.filter(r => r.scenario === scenario && (cumulative ? r.year <= year : r.year === year));
    return {year, scenario, ...Object.fromEntries(["launches","flights","distance"].map(key =>
      [key, selected.reduce((sum, r) => sum + r[key], 0)]))};
  }));
}

// Verify legacy assumptions (4, 14, 36 affected/launch; nautical miles converted to km via 1.852).
const old = calculate(legacy, [4,14,36], [21.20,33.84,46.48].map(n => n * 1.852));
const rounded = rows => [rows.map(r => Math.round(r.flights)), rows.map(r => Math.round(r.distance / 1000))];
assert.deepEqual(rounded(aggregate(old, false)), [[334,1297,3665,346,1477,4558,359,1531,5510],[13,81,315,14,93,392,14,96,474]]);
assert.deepEqual(rounded(aggregate(old, true)), [[334,1297,3665,1020,4225,12326,1731,7259,22863],[13,81,315,40,265,1061,68,455,1968]]);
// Verify interpolated launch counts and updated 2027 scenario outputs (1, 5, 10 affected/launch).
assert.deepEqual(planned, [[82,91,100],[82,93,105],[82,96,110],[82,98,115],[82,100,120]]);
const updated = calculate(planned, [1,5,10], [6.46,17.39,34.56]);
assert.deepEqual(aggregate(updated, false).slice(0,3).map(r => Math.round(r.flights)), [83,463,1018]);

// SVG palette and primitive element helpers.
const colors = ["#4c78a8","#f58518","#e45756"];
const fmt = n => n.toLocaleString("en-US");
/** Render an SVG <text> element with XML-escaped ampersands. */
const label = (x,y,s,size,anchor="middle",options="") =>
  '<text x="'+x+'" y="'+y+'" font-size="'+size+'" text-anchor="'+anchor+'" '+options+'>'+String(s).replaceAll("&","&amp;")+'</text>';
/** Render an SVG <line> element. */
const line = (x,y,x2,y2,stroke,extra="") => '<line x1="'+x+'" y1="'+y+'" x2="'+x2+'" y2="'+y2+'" stroke="'+stroke+'" '+extra+'/>';
/** Render an SVG <rect> element. */
const rect = (x,y,w,h,fill,extra="") => '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" fill="'+fill+'" '+extra+'/>';

/**
 * Build a two-panel SVG chart showing modeled affected flight instances and extra distance.
 * @param {object[]} rows Aggregated rows for displayYears × cases.
 * @param {boolean} cumulative True for cumulative multi-year totals, false for annual snapshots.
 */
function figure(rows, cumulative) {
  const title = cumulative ? "Vandenberg Cumulative 1-, 3- & 5-Year Impact Scenarios (2027–2031)"
    : "Vandenberg Annual Impact Scenarios in Years 1, 3 & 5 (2027, 2029, 2031)";
  const bottom = 763, top = 104, width = 920;
  const marks = [label(1100,46,title,33,"middle",'font-weight="700"')];
  // Left panel (i=0) plots affected flight instances; right panel (i=1) plots thousands of km.
  for (const [i,key] of ["flights","distance"].entries()) {
    const left = [146,1237][i];
    const distance = i === 1;
    const values = rows.map(row => row[key] / (distance ? 1000 : 1));
    const step = distance ? (cumulative ? 50 : 10) : (cumulative ? 1000 : 250);
    // Pad the y-axis upper bound by 8% and snap up to the next tick step.
    const max = Math.ceil(Math.max(...values) * 1.08 / step) * step;
    const y = value => bottom - value * (bottom - top) / max;
    const metric = distance ? "Hypothetical Extra Distance" : "Modeled Affected Flight Instances";
    const axis = distance ? "Thousands of km" : "Affected flight instances";
    marks.push(label(left+width/2,89,(cumulative ? "Cumulative " : "Annual ")+metric.replace(/^Modeled /,""),29),
      label(left-110,436,axis,24,"middle",'transform="rotate(-90 '+(left-110)+' 436)"'));
    for (let tick = 0; tick <= max; tick += step) {
      marks.push(line(left,y(tick),left+width,y(tick),"#cfcfcf",'stroke-dasharray="6 4"'),
        line(left-8,y(tick),left,y(tick),"#111"), label(left-16,y(tick)+8,fmt(tick),23,"end"));
    }
    // Position 3 grouped bars (72px wide each) inside each milestone year group.
    values.forEach((value,k) => {
      const group = Math.floor(k/3);
      const x = left + width * (group+0.5)/3 + (k%3-1)*72;
      marks.push(rect(x-36,y(value),72,bottom-y(value),colors[k%3]),
        label(x,y(value)-8,distance ? fmt(Number(value.toFixed(value < 10 ? 1 : 0)))+"k" : fmt(Math.round(value)),21));
      if (k%3 === 1) {
        marks.push(label(x,800,cumulative ? (1+2*group)+"-Year Total" : "Year "+(1+2*group),24),
          label(x,829,cumulative && group ? "(2027–"+displayYears[group]+")" : "("+displayYears[group]+")",23));
      }
    });
    marks.push(rect(left,top,width,bottom-top,"none",'stroke="#111" stroke-width="2"'));
    // Add the scenario color legend inside the upper-left corner of the distance panel.
    if (distance) {
      marks.push(rect(left+12,top+10,408,103,"#fff",'stroke="#b8b8b8"'));
      cases.forEach((name,j) => marks.push(rect(left+23,top+23+j*28,38,15,colors[j]),
        label(left+73,top+38+j*28,name+" cadence × "+name.toLowerCase()+" impact",20,"start")));
    }
  }
  marks.push(label(1100,859,"Distance assumes every affected flight reroutes. Totals are hypothetical and unvalidated.",22),
    label(1100,886,"Traffic grows 1.8% per year. Paths after 2027 are illustrative. More than 100 Falcon launches per year requires additional authorization.",20));
  return '<svg xmlns="http://www.w3.org/2000/svg" width="2200" height="905" viewBox="0 0 2200 905" role="img"><title>'+title.replaceAll("&","&amp;")+'</title>'+rect(0,0,2200,905,"#fff")+'<g font-family="DejaVu Sans, Arial, sans-serif" fill="#111">'+marks.join("\n")+'</g></svg>';
}

/**
 * Write scenario records to a new CSV file without overwriting existing outputs.
 * @param {string} out Output directory path.
 * @param {string} name Base filename without extension.
 * @param {object[]} rows Array of flat row objects.
 */
function csv(out, name, rows) {
  const fields = Object.keys(rows[0]);
  // Use wx flag so existing outputs are never silently overwritten.
  fs.writeFileSync(path.join(out,name+".csv"), [fields.join(","),...rows.map(r => fields.map(k => r[k]).join(","))].join("\n")+"\n", {flag:"wx"});
}

/** CLI entry point: create a fresh output directory and export verification CSVs and SVG/PNG pairs. */
async function main() {
  const out = process.argv[2];
  if (!out) throw new Error("Usage: node generate.cjs NEW_OUTPUT_DIRECTORY");
  fs.mkdirSync(out);
  csv(out,"victor_original_annual_verification",old);
  csv(out,"victor_original_cumulative_verification",aggregate(old,true));
  csv(out,"updated_annual_2027_2031",updated);
  csv(out,"updated_cumulative_1_3_5yr",aggregate(updated,true));
  for (const [cumulative,name] of [[false,"annual_in_1_3_5yr_estimates_updated"],[true,"cumulative_1_3_5yr_estimates_updated"]]) {
    const svg = figure(aggregate(updated,cumulative),cumulative);
    fs.writeFileSync(path.join(out,name+".svg"),svg,{flag:"wx"});
    await sharp(Buffer.from(svg)).png().toFile(path.join(out,name+".png"));
  }
  console.log("Verified all 36 original chart labels and the updated launch paths and 2027 totals.");
}
main().catch(error => { console.error(error); process.exitCode = 1; });
