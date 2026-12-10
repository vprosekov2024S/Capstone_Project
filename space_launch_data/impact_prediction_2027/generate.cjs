/**
 * Standalone deterministic generator for 2027 Vandenberg scenario figures and verification CSVs.
 * Reads literature/team-assumption inputs from csv/impact_prediction_assumptions.csv and renders
 * 16:9 (1920x1080) SVG/PNG charts without modifying observed empirical predictor outputs.
 */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const sharp = require("sharp");

// Input parameter table and shared SVG color palette.
const source = path.join(__dirname, "csv", "impact_prediction_assumptions.csv");
const ink = "#111111";
const muted = "#414141";
const gridline = "#cfcfcf";
const axis = "#222222";
const blue = "#4c78a8";
const green = "#e45756";
const orange = "#f58518";
const purple = "#674596";
const gray = "#808080";
const scenarioColors = [blue, orange, green, purple];
const countSources = "Sources: 2025 Vandenberg Falcon Final EIS, Table 2.1-1; FAA FY2026–2046, p. 41; GAO-19-437, p. 37.";
const display = value => Math.round(value).toLocaleString("en-US");
const escapeXml = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

/** Render an SVG <text> element with optional color, weight, anchor, and rotation. */
function text(x, y, value, size, { color = ink, bold = false, anchor = "start", rotate = 0 } = {}) {
  const transform = rotate ? ` transform="rotate(${rotate} ${x} ${y})"` : "";
  return `<text x="${x}" y="${y}" font-size="${size}" fill="${color}" font-weight="${bold ? 700 : 400}" text-anchor="${anchor}"${transform}>${escapeXml(value)}</text>`;
}

/** Render an SVG <rect> element with optional stroke styling. */
function rect(x, y, width, height, fill, stroke = "none", strokeWidth = 0) {
  return `<rect x="${x}" y="${y}" width="${width}" height="${height}" fill="${fill}" stroke="${stroke}" stroke-width="${strokeWidth}"/>`;
}

/** Render an SVG <line> element with optional dash pattern. */
function line(x1, y1, x2, y2, color = gridline, width = 2, dash = "") {
  const dashes = dash ? ` stroke-dasharray="${dash}"` : "";
  return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="${width}"${dashes}/>`;
}

/**
 * Wrap chart marks in a 1440x810 (16:9) accessible SVG frame with title, hatch pattern, and notes.
 * Source citations are stored in <desc> metadata rather than repeated in visible slide footers.
 */
function frame(title, description, marks, notes) {
  const visibleNotes = notes.filter(note => !/^(Source|Sources):/.test(note));
  return `<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="810" viewBox="0 0 1440 810" role="img" aria-labelledby="title desc">
<title id="title">${escapeXml(title)}</title>
<desc id="desc">${escapeXml([description, ...notes].join(" "))}</desc>
<rect width="1440" height="810" fill="#fff"/>
<defs><pattern id="stress" patternUnits="userSpaceOnUse" width="13" height="13" patternTransform="rotate(35)"><rect width="13" height="13" fill="#eee9f5"/><path d="M 2 0 V 13" stroke="${purple}" stroke-width="3"/></pattern></defs>
<g font-family="DejaVu Sans, Arial, sans-serif">
${text(720, 69, title, 41, { bold: true, anchor: "middle" })}
${marks.join("\n")}
${visibleNotes.map((note, i) => text(720, 750 + i * 29, note, 21, { color: muted, anchor: "middle" })).join("\n")}
</g>
</svg>
`;
}

// Plot box bounds inside the 1440x810 viewBox.
const left = 154;
const right = 1336;
const top = 130;
const bottom = 590;

/** Build y-axis gridlines, tick labels, border frame, and rotated y-axis title. */
function yAxis(label, ticks) {
  const min = ticks[0];
  const max = ticks.at(-1);
  const y = value => bottom - (value - min) * (bottom - top) / (max - min);
  const marks = [
    ...ticks.flatMap(tick => [
      line(left, y(tick), right, y(tick), tick === min ? axis : gridline, tick === min ? 2 : 1, tick === min ? "" : "6 4"),
      text(left - 17, y(tick) + 8, tick.toLocaleString("en-US"), 24, { color: muted, anchor: "end" }),
    ]),
    rect(left, top, right - left, bottom - top, "none", axis, 2),
    text(53, (top + bottom) / 2, label, 26, { anchor: "middle", rotate: -90 }),
  ];
  return { y, marks };
}

/** Render a grouped or single-series bar chart within the standard frame. */
function barPlot({ title, description, notes, groups, ticks, axisLabel, legend = [], format = display }) {
  const { y, marks } = yAxis(axisLabel, ticks);
  const spacing = (right - left) / groups.length;
  const barWidth = groups.length > 3 ? 145 : 164;
  groups.forEach(({ label, detail, bars }, i) => {
    const center = left + spacing * (i + 0.5);
    bars.forEach(({ value, color, hatched }, j) => {
      const x = center + (j - (bars.length - 1) / 2) * barWidth;
      marks.push(
        rect(x - barWidth / 2, y(value), barWidth, bottom - y(value), hatched ? "url(#stress)" : color,
          hatched ? color : "none", hatched ? 2 : 0),
        text(x, y(value) - 15, format(value), 32, { bold: true, anchor: "middle" }),
      );
    });
    marks.push(text(center, bottom + 39, label, 27, { bold: true, anchor: "middle" }));
    if (detail) marks.push(text(center, bottom + 70, detail, 21, { color: muted, anchor: "middle" }));
  });
  legend.forEach(({ x, label, color }) => {
    marks.push(rect(x, 689, 26, 19, color), text(x + 38, 706, label, 22));
  });
  return frame(title, description, marks, notes);
}

/** Render Figure 01 (baseline 3 scenarios) or Figure 02 (with hatched Stress test). */
function annualFigure(rows, stress, traffic) {
  return barPlot({
    title: stress ? "2027 scenarios with a stress test" : "Affected flight instances in 2027",
    description: rows.map(row => `${row.name}: ${display(row.annual)} modeled affected flight instances`).join(". "),
    axisLabel: "Modeled affected flight instances per year",
    ticks: stress ? [0, 500, 1000, 1500, 2000, 2500] : [0, 250, 500, 750, 1000, 1250],
    groups: rows.map(({ name, launches, rate, annual, color }) => ({
      label: name === "Stress" ? "Stress test" : name,
      detail: `${launches} launches × ${rate} per launch`,
      bars: [{ value: annual, color, hatched: name === "Stress" }],
    })),
    notes: [`Hypothetical impacts at Vandenberg. Traffic ×${traffic}.`, countSources],
  });
}

/** Render Figure 03: 4x3 sensitivity heatmap across per-launch rates and annual launch counts. */
function heatmap(grid, launches, rates, paired, traffic) {
  const max = Math.max(...grid.map(row => row.annual));
  const xAt = i => 330 + i * 305;
  const yAt = i => 174 + i * 102;
  const marks = [
    text(786, 137, "Modeled annual affected flight instances", 29, { bold: true, anchor: "middle" }),
    text(786, 643, "Annual launches", 26, { bold: true, anchor: "middle" }),
    text(155, 370, "Affected flights per launch", 23, { anchor: "middle", rotate: -90 }),
    ...launches.map((count, i) => text(xAt(i) + 149, 605, count, 28, { bold: true, anchor: "middle" })),
    ...rates.map((rate, i) => text(310, yAt(i) + 57, rate === 20 ? "20 (stress)" : rate, 24, { anchor: "end" })),
    ...grid.flatMap(({ launches: count, rate, annual }) => {
      const x = xAt(launches.indexOf(count));
      const y = yAt(rates.indexOf(rate));
      // Linearly interpolate cell fill between pale (#f0f5fa) and dark blue (#315883).
      const share = annual / max;
      const pale = [240, 245, 250];
      const dark = [49, 88, 131];
      const rgb = pale.map((start, i) => Math.round(start + (dark[i] - start) * share));
      const match = paired.find(row => row.launches === count && row.rate === rate && row.name !== "Stress");
      const labelColor = share > 0.65 ? "#fff" : ink;
      const cell = [
        rect(x, y, 298, 96, `rgb(${rgb.join(",")})`),
        text(x + 149, y + (match ? 51 : 61), display(annual), 37, { bold: true, anchor: "middle", color: labelColor }),
      ];
      // Highlight the three paired scenarios (Low, Middle, High) with colored borders.
      if (match) {
        cell.push(rect(x + 3, y + 3, 292, 90, "none", match.color, 6));
        cell.push(text(x + 149, y + 79, match.name, 20, { bold: true, anchor: "middle", color: labelColor }));
      }
      return cell;
    }),
    // Dashed horizontal band isolating the middle rate row (5 affected flights/launch).
    line(325, yAt(1) - 3, 1243, yAt(1) - 3, gray, 2, "7 5"),
    line(325, yAt(1) + 99, 1243, yAt(1) + 99, gray, 2, "7 5"),
  ];
  return frame("What Drives Annual Aviation Disruption?",
    "All twelve hypothetical combinations. Outlined cells label the low, middle and high paired scenarios.",
    marks, [`Hypothetical 2027 cases · Traffic ×${traffic}`, countSources]);
}

/** Render Figure 04 (curve) or 04b (bar comparison) showing the 18% break-even per-launch threshold. */
function breakEvenFigure(rows, baseline, traffic, compare) {
  const reference = rows[0];
  const last = rows.at(-1);
  const title = `Break-even at 100 launches: ${last.reduction}% lower impact`;
  const description = `From ${reference.rate.toFixed(2)} at ${reference.launches} launches to ${last.rate.toFixed(2)} at ${last.launches}, holding annual modeled impact constant.`;
  const notes = [
    `Illustrative reference: ${reference.rate} affected instances per launch at ${reference.launches} launches (about ${display(baseline)} per year, traffic ×${traffic}).`,
    `With traffic held fixed, ${reference.launches} ÷ ${last.launches} gives ${display(100 - last.reduction)}% of the reference rate. The reduction is a mathematical threshold.`,
  ];
  const axisLabel = "Affected instances per launch";
  if (compare) {
    return barPlot({
      title, description, notes, axisLabel, ticks: [0, 1, 2, 3, 4, 5, 6],
      groups: [reference, last].map((row, i) => ({
        label: `${row.launches} launches`,
        detail: i === 0 ? "Illustrative reference" : "Same annual total",
        bars: [{ value: row.rate, color: i === 0 ? gray : blue }],
      })),
      format: value => value.toFixed(2),
    });
  }
  const { y, marks } = yAxis(axisLabel, [3.5, 4, 4.5, 5, 5.5]);
  const x = row => 260 + 960 * (row.launches - reference.launches) / (last.launches - reference.launches);
  marks.push(line(x(reference), y(reference.rate), x(last), y(reference.rate), gray, 2, "8 8"));
  marks.push(...rows.slice(1).map((row, i) => line(x(rows[i]), y(rows[i].rate), x(row), y(row.rate), blue, 5)));
  rows.forEach((row, i) => {
    marks.push(
      `<circle cx="${x(row)}" cy="${y(row.rate)}" r="9" fill="${blue}" stroke="#fff" stroke-width="2"/>`,
      text(x(row), y(row.rate) - 20, row.rate.toFixed(2), 33, { color: blue, bold: true, anchor: "middle" }),
      text(x(row), bottom + 40, row.launches, 26, { bold: true, anchor: "middle" }),
    );
    if (i === 0) marks.push(text(x(row), bottom + 71, "Reference", 21, { color: muted, anchor: "middle" }));
  });
  marks.push(text(745, 690, "Falcon launches in 2027", 26, { anchor: "middle" }));
  return frame(title, description, marks, notes);
}

/** Write RFC 4180 CSV rows strictly to a new file (wx flag prevents accidental overwrite). */
function writeCsv(target, header, rows) {
  const field = value => {
    const fieldText = String(value);
    return /[",\r\n]/.test(fieldText) ? `"${fieldText.replaceAll('"', '""')}"` : fieldText;
  };
  const data = [header, ...rows].map(row => row.map(field).join(",")).join("\n") + "\n";
  return fs.writeFile(target, data, { flag: "wx" });
}

/** Load assumption CSV, verify derived scenario arithmetic, and render all SVG/PNG/CSV outputs. */
async function main() {
  if (process.argv.length !== 3) throw new Error("Usage: node generate.cjs NEW_OUTPUT_DIRECTORY");
  const output = path.resolve(process.argv[2]);
  // Parse group/name -> numeric value lookup from assumptions CSV.
  const data = new Map((await fs.readFile(source, "utf8")).trim().split(/\r?\n/).slice(1).map(record => {
    const [group, name, value] = record.split(",");
    return [`${group}/${name}`, Number(value)];
  }));
  const get = (group, name) => {
    const value = data.get(`${group}/${name}`);
    assert(Number.isFinite(value), `Missing or invalid input: ${group}/${name}`);
    return value;
  };
  const cases = ["low", "middle", "high"];
  const launches = cases.map(name => get("launches", name));
  const rates = [...cases, "stress"].map(name => get("affected", name));
  const traffic = get("traffic", "2027");
  // Scale traffic multiplier to integer thousandths to avoid IEEE-754 decimal drift.
  const trafficMilli = Math.round(traffic * 1000);
  assert.equal(trafficMilli / 1000, traffic);
  const annual = (count, rate) => count * rate * trafficMilli / 1000;
  // Build paired scenarios, 4x3 sensitivity grid, legacy comparison, break-even curve, and distance benchmarks.
  const paired = [...cases, "stress"].map((name, i) => {
    const count = launches[Math.min(i, 2)];
    return { name: ["Low", "Middle", "High", "Stress"][i], launches: count,
      rate: rates[i], annual: annual(count, rates[i]), color: scenarioColors[i] };
  });
  const grid = rates.flatMap(rate => launches.map(count => ({ launches: count, rate, annual: annual(count, rate) })));
  const legacy = cases.map((name, i) => {
    const rate = get("legacy_affected", name);
    return { rate, annual: annual(launches[i], rate) };
  });
  const breakEven = launches.map(count => ({
    launches: count, numerator: launches[0] * rates[1], denominator: count,
    rate: launches[0] * rates[1] / count,
    reduction: 100 * (count - launches[0]) / count,
  }));
  const benchmarkDays = [1, 2, 6];
  const distance = cases.map((name, i) => {
    const nm = get("detour", name);
    // Exact integer conversion from hundredths of nautical miles (1 NM = 1,852 m).
    const km = Math.round(nm * 100) * 1852 / 100000;
    return { name: ["Low benchmark", "Middle benchmark", "High benchmark"][i],
      day: benchmarkDays[i], nm, km, color: i === 1 ? blue : gray };
  });
  const context = ["FY2024", "FY2025"].map(year => ({
    year, west: get("licensed_vandenberg", year),
    cape: get("licensed_cape", year), kennedy: get("licensed_kennedy", year),
  }));
  const baseline = annual(launches[0], rates[1]);
  // Assert exact deterministic arithmetic before rendering figures or CSVs.
  assert.deepEqual(paired.map(row => row.annual), [83.476, 463.190, 1018, 2036]);
  assert.deepEqual(grid.map(row => row.annual), [83.476, 92.638, 101.800, 417.380, 463.190, 509, 834.760, 926.380, 1018, 1669.520, 1852.760, 2036]);
  assert.deepEqual(legacy.map(row => row.annual), [333.904, 1296.932, 3664.800]);
  assert.equal(breakEven[2].reduction, 18);
  for (const row of breakEven) assert.equal(Number(annual(row.launches, row.rate).toFixed(3)), baseline);
  assert.deepEqual(distance.map(row => row.km), [6.46348, 17.39028, 34.55832]);
  assert.deepEqual(context.map(row => [row.west, row.cape + row.kennedy]), [[41, 78], [61, 102]]);

  // Construct all SVG documents keyed by output basename.
  const figures = {
    "01_annual_affected_flight_instances": annualFigure(paired.slice(0, 3), false, traffic),
    "02_annual_with_stress_case": annualFigure(paired, true, traffic),
    "03_sensitivity_heatmap": heatmap(grid, launches, rates, paired, traffic),
    "04_break_even_18_percent": breakEvenFigure(breakEven, baseline, traffic, false),
    "04b_break_even_comparison": breakEvenFigure(breakEven, baseline, traffic, true),
    "04c_break_even_same_disruption": (() => {
      const first = breakEven[0];
      const last = breakEven.at(-1);
      const { y, marks } = yAxis("Affected flight instances per year", [0, 100, 200, 300, 400, 500, 600]);
      const centers = [351, 745, 1139];
      marks.push(text(720, 113, last.reduction + "% fewer affected flights per launch would offset the increase from 82 to 100 launches.", 25, { bold: true, anchor: "middle" }));
      const values = [baseline, annual(last.launches, first.rate), baseline];
      const labels = [["82 launches", "5 affected flights / launch"], ["100 launches", "5 affected flights / launch"],
        ["100 launches", "4.1 affected flights / launch"]];
      marks.push(line(left, y(baseline), right, y(baseline), blue, 2, "6 7"));
      values.forEach((value, i) => {
        const x = centers[i];
        marks.push(rect(x - 101, y(value), 202, bottom - y(value), [blue, orange, blue][i]),
          text(x, y(value) - 12, display(value), 43, { bold: true, anchor: "middle" }),
          text(x, 632, labels[i][0], 29, { bold: true, anchor: "middle" }),
          text(x, 666, labels[i][1], 25, { anchor: "middle", color: muted }));
      });
      marks.push(text(720, 725, "Hypothetical 2027 comparison · Same traffic assumption", 23, { anchor: "middle", color: muted }));
      return frame("More Launches, Same Annual Disruption?",
        "Three hypothetical launch cases give 417, 509 and 417 modeled affected flight instances. The same 1.018 traffic multiplier applies to all cases.",
        marks, []);
    })(),

    "05_distance_benchmarks": barPlot({
      title: "Extra distance per rerouted flight",
      description: "Three averages from the 2015 FAA simulation. Day 2 includes reroutes around Pacific coastal restrictions.",
      axisLabel: "Mean extra distance (km)",
      ticks: [0, 10, 20, 30, 40],
      groups: distance.map(({ day, nm, km, color }, i) => ({
        label: i === 1 ? "Pacific-related benchmark" : `Day ${day}`,
        detail: i === 1 ? `Day ${day} · ${nm.toFixed(2)} NM` : `${nm.toFixed(2)} NM`,
        bars: [{ value: km, color }],
      })),
      format: value => value.toFixed(2),
      notes: ["Selected simulation-day averages for rerouted flights. NM = nautical miles.",
        "Source: FAA DOT/FAA/TC-TN15/14 (2015), Figure 8, p. 18."],
    }),
    "06_original_vs_updated_counts": barPlot({
      title: "Original and updated 2027 scenarios",
      description: "Victor's original counts at 4, 14 and 36 affected instances per launch compared with the updated 1, 5 and 10.",
      axisLabel: "Modeled affected flight instances per year",
      ticks: [0, 1000, 2000, 3000, 4000],
      groups: paired.slice(0, 3).map((row, i) => ({
        label: `${row.launches} launches`,
        detail: `${legacy[i].rate} → ${row.rate} assumed per launch`,
        bars: [{ value: legacy[i].annual, color: gray }, { value: row.annual, color: blue }],
      })),
      legend: [{ x: 505, label: "Original", color: gray }, { x: 753, label: "Updated", color: blue }],
      notes: [`Both use the same Vandenberg launch counts and ${traffic} traffic multiplier. Per-launch inputs are hypothetical.`,
        "Sources: Victor’s draft and FAA Florida operational example (2023); updated assumptions informed by GAO-19-437."],
    }),
    "07_worked_middle_case": frame("How We Estimate Annual Aviation Impacts",
      "Three hypothetical 2027 cases use the same traffic multiplier. Annual affected flight instances equal annual launches times affected flights per launch times the traffic multiplier.",
      [
        text(720, 151, "Annual affected flight instances =", 36, { bold: true, anchor: "middle" }),
        text(720, 202, "Annual launches × affected flights per launch × traffic multiplier", 31, { anchor: "middle" }),
        line(220, 261, 1220, 261, axis),
        ...paired.slice(0, 3).flatMap((row, i) => {
          const y = 357 + i * 112;
          return [
            text(252, y, row.name, 35, { bold: true, color: row.color }),
            text(833, y, row.launches + " × " + row.rate + " × " + traffic + " ≈", 48, { anchor: "end" }),
            text(1017, y, display(row.annual), 50, { bold: true, color: row.color, anchor: "middle" }),
            line(220, y + 38, 1220, y + 38),
          ];
        }),
      ], ["Hypothetical 2027 scenarios", countSources]),
    ...Object.fromEntries([false, true].map(longer => {
      const { y, marks } = yAxis("Launches", [0, 25, 50, 75, 100, 125]);
      const first = 219;
      const step = longer ? 120 : 130;
      const start = 955;
      const end = 1275;
      // Historical orbital launch bars (2021-2026) across all operators; 2026 highlighted in blue.
      [6, 16, 30, 47, 66, 77].forEach((value, i) => {
        const x = first + i * step;
        marks.push(
          rect(x - 34, y(value), 68, bottom - y(value), i === 5 ? blue : gray),
          text(x, y(value) - 14, value, 30, { bold: true, anchor: "middle" }),
          text(x, 633, 2021 + i, 25, { anchor: "middle" }),
        );
      });
      // Render either 2027-2031 trajectory lines (longer=true) or 2027 outlined bars (longer=false).
      launches.forEach((value, i) => {
        const color = scenarioColors[i];
        if (longer) {
          const finish = i === 2 ? value + 4 * 5 : value;
          marks.push(
            line(start, y(value), end, y(finish), color, 4, i === 2 ? "9 7" : ""),
            rect(start - 4, y(value) - 4, 8, 8, color),
            text(start - 12, y(value) + 7, value, 21, { bold: true, anchor: "end", color }),
            text(end + 12, y(finish) + 7, finish, 21, { bold: true, color }),
          );
        } else {
          const x = first + (i + 6) * step;
          marks.push(
            rect(x - 34, y(value), 68, bottom - y(value), "none", color, 4),
            text(x, y(value) - 14, value, 30, { bold: true, anchor: "middle" }),
            text(x, 633, "2027", 25, { anchor: "middle" }),
            text(x, 660, paired[i].name, 21, { bold: true, anchor: "middle" }),
          );
        }
      });
      if (longer) marks.push(
        text(start, 633, "2027", 25, { anchor: "middle" }),
        text(end, 633, "2031", 25, { anchor: "middle" }),
        text(1120, 678, "Illustrative paths after 2027", 23, { bold: true, anchor: "middle" }),
      );
      const title = longer ? "Vandenberg launches and illustrative paths" : "Vandenberg launch activity keeps climbing";
      const notes = [
        "Solid bars: orbital launches, all operators. 2026 is year to date. 2027 scenarios are Falcon only.",
        longer ? "Dashed path above 100: hypothetical Falcon expansion requiring additional authorization."
          : "Sources: Flight Atlas annual site records and Falcon Final EIS, Table 2.1-1.",
      ];
      return [longer ? "08b_launch_growth_paths" : "08_launch_growth_context",
        frame(title, notes.join(" "), marks, notes)];
    })),
    "08c_launch_growth_outlook": (() => {
      const { y, marks } = yAxis("Launches", [0, 25, 50, 75, 100, 125]);
      const xAt = year => 216 + (year - 2021) * 87;
      const start = xAt(2027);
      const end = xAt(2031);
      [6, 16, 30, 47, 66, 77].forEach((value, i) => {
        const x = xAt(2021 + i);
        marks.push(rect(x - 28, y(value), 56, bottom - y(value), i === 5 ? blue : gray),
          text(x, y(value) - 13, value, 32, { bold: true, anchor: "middle" }));
      });
      // Illustrative 2027->2031 paths: steady 82, 100 authorization cap, and 120 expansion.
      const endpoints = [launches[0], launches[2], launches[2] + 20];
      const labels = ["82 · Steady", "100 · Limit", "120 · Expansion"];
      launches.forEach((value, i) => {
        const color = scenarioColors[i];
        const finish = endpoints[i];
        marks.push(line(start, y(value), end, y(finish), color, 7, i === 2 ? "12 8" : ""),
          rect(start - 4, y(value) - 4, 8, 8, color),
          text(start - 14, y(value) + 9, value, 27, { bold: true, color, anchor: "end" }),
          text(end + 16, y(finish) + 10, labels[i], 29, { bold: true, color }));
      });
      [2021, 2022, 2023, 2024, 2025, 2026, 2027, 2029, 2031].forEach(year =>
        marks.push(text(xAt(year), 632, year, 23, { anchor: "middle" })));
      marks.push(text(451, 682, "Recorded orbital launches", 24, { bold: true, anchor: "middle" }),
        text(967, 682, "Illustrative Falcon paths", 24, { bold: true, anchor: "middle" }));
      return frame("Three paths for Vandenberg launch activity",
        "2027 Falcon cases of 82, 91 and 100 lead to illustrative 2031 values of 82, 100 and 120.",
        marks, ["History covers all operators. The 2026 total is year to date. The paths after 2027 are hypothetical.",
          "Falcon launch activity above 100 per year would require additional authorization."]);
    })(),

  };

  // Create a fresh output directory tree and render SVG + 1920x1080 PNG pairs.
  await fs.mkdir(output);
  const figuresDir = path.join(output, "figures");
  const csvDir = path.join(output, "csv");
  await Promise.all([fs.mkdir(figuresDir), fs.mkdir(csvDir)]);
  for (const [name, svg] of Object.entries(figures)) {
    const base = path.join(figuresDir, name);
    const png = await sharp(Buffer.from(svg), { density: 144 }).resize(1920, 1080).png().toBuffer();
    await Promise.all([fs.writeFile(base + ".svg", svg), fs.writeFile(base + ".png", png)]);
  }
  await Promise.all([
    fs.copyFile(source, path.join(csvDir, path.basename(source))),
    writeCsv(path.join(csvDir, "impact_prediction_results_2027.csv"),
      ["view", "year", "case", "launches", "hypothetical_affected_per_launch", "traffic_multiplier", "annual_modeled_affected_instances"],
      [...paired.map(row => ["paired_scenarios", row.name, row]), ...grid.map(row => ["independent_sensitivity", "", row]),
        ...legacy.map((row, i) => ["original_reconstruction", cases[i], { ...row, launches: launches[i] }])]
        .map(([view, name, row]) => [view, 2027, name, row.launches, row.rate, traffic, row.annual.toFixed(3)])),
    writeCsv(path.join(csvDir, "break_even_2027.csv"),
      ["launches", "reference_launches", "reference_affected_per_launch", "traffic_multiplier", "rate_numerator", "rate_denominator",
        "break_even_rate_per_launch", "reduction_percent", "annual_instances_at_break_even", "annual_instances_at_reference_rate"],
      breakEven.map(row => [row.launches, launches[0], rates[1], traffic, row.numerator, row.denominator,
        row.rate.toFixed(9), row.reduction.toFixed(9), baseline.toFixed(3), annual(row.launches, rates[1]).toFixed(3)])),
    writeCsv(path.join(csvDir, "distance_benchmarks.csv"),
      ["benchmark", "simulation_day", "nautical_miles_per_rerouted_flight", "km_per_rerouted_flight", "status"],
      distance.map(row => [row.name, row.day, row.nm, row.km.toFixed(5), "FAA 2015 multi-operation modeled day mean"])),
    writeCsv(path.join(csvDir, "licensed_launches_context.csv"),
      ["fiscal_year", "vandenberg", "cape_canaveral", "kennedy", "florida_combined", "metric"],
      context.map(row => [row.year, row.west, row.cape, row.kennedy, row.cape + row.kennedy, "FAA-licensed launches excluding reentries"])),
  ]);
  console.log(`Verified annual scenarios, grid, legacy comparison, break-even, unit conversions and launch context. Exported ${Object.keys(figures).length} figure pairs.`);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
