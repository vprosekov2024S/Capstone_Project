// Standalone deterministic figures. The empirical predictor is independent.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const sharp = require("sharp");

const source = path.join(__dirname, "csv", "impact_prediction_assumptions.csv");
const ink = "#182b3a";
const muted = "#495b69";
const gridline = "#dfe6eb";
const axis = "#6e7d89";
const blue = "#0072b2";
const green = "#008468";
const orange = "#c44e00";
const purple = "#674596";
const gray = "#788a98";
const scenarioColors = [blue, green, orange, purple];
const countSources = "Sources: 2025 Vandenberg Falcon Final EIS, Table 2.1-1; FAA FY2026–2046, p. 41; GAO-19-437, p. 37.";
const display = value => Math.round(value).toLocaleString("en-US");
const escapeXml = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

function text(x, y, value, size, { color = ink, bold = false, anchor = "start", rotate = 0 } = {}) {
  const transform = rotate ? ` transform="rotate(${rotate} ${x} ${y})"` : "";
  return `<text x="${x}" y="${y}" font-size="${size}" fill="${color}" font-weight="${bold ? 700 : 400}" text-anchor="${anchor}"${transform}>${escapeXml(value)}</text>`;
}

function rect(x, y, width, height, fill, stroke = "none", strokeWidth = 0) {
  return `<rect x="${x}" y="${y}" width="${width}" height="${height}" fill="${fill}" stroke="${stroke}" stroke-width="${strokeWidth}"/>`;
}

function line(x1, y1, x2, y2, color = gridline, width = 2, dash = "") {
  const dashes = dash ? ` stroke-dasharray="${dash}"` : "";
  return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="${width}"${dashes}/>`;
}

function frame(title, description, marks, notes) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="810" viewBox="0 0 1440 810" role="img" aria-labelledby="title desc">
<title id="title">${escapeXml(title)}</title>
<desc id="desc">${escapeXml(description)}</desc>
<rect width="1440" height="810" fill="#fff"/>
<defs><pattern id="stress" patternUnits="userSpaceOnUse" width="13" height="13" patternTransform="rotate(35)"><rect width="13" height="13" fill="#eee9f5"/><path d="M 2 0 V 13" stroke="${purple}" stroke-width="3"/></pattern></defs>
<g font-family="Segoe UI, Arial, sans-serif">
${text(720, 69, title, 41, { bold: true, anchor: "middle" })}
${marks.join("\n")}
${notes.map((note, i) => text(100, 748 + i * 30, note, 19, { color: muted })).join("\n")}
</g>
</svg>
`;
}

const left = 154;
const right = 1336;
const top = 130;
const bottom = 590;

function yAxis(label, ticks) {
  const min = ticks[0];
  const max = ticks.at(-1);
  const y = value => bottom - (value - min) * (bottom - top) / (max - min);
  const marks = [
    ...ticks.flatMap(tick => [
      line(left, y(tick), right, y(tick), tick === min ? axis : gridline),
      text(left - 17, y(tick) + 8, tick.toLocaleString("en-US"), 24, { color: muted, anchor: "end" }),
    ]),
    line(left, top, left, bottom, axis),
    text(53, (top + bottom) / 2, label, 26, { anchor: "middle", rotate: -90 }),
  ];
  return { y, marks };
}

function barPlot({ title, description, notes, groups, ticks, axisLabel, legend = [], format = display }) {
  const { y, marks } = yAxis(axisLabel, ticks);
  const spacing = (right - left) / groups.length;
  const barWidth = groups.length > 3 ? 145 : 164;
  groups.forEach(({ label, detail, bars }, i) => {
    const center = left + spacing * (i + 0.5);
    bars.forEach(({ value, color, hatched }, j) => {
      const x = center + (j - (bars.length - 1) / 2) * (barWidth + 24);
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
    notes: [`Hypothetical impacts at Vandenberg. All cases use a ${traffic} traffic multiplier.`, countSources],
  });
}

function heatmap(grid, launches, rates, paired, traffic) {
  const max = Math.max(...grid.map(row => row.annual));
  const xAt = i => 330 + i * 305;
  const yAt = i => 174 + i * 102;
  const marks = [
    text(786, 643, "Falcon launches in 2027", 26, { bold: true, anchor: "middle" }),
    text(155, 370, "Assumed affected instances per launch", 23, { anchor: "middle", rotate: -90 }),
    ...launches.map((count, i) => text(xAt(i) + 149, 605, count, 28, { bold: true, anchor: "middle" })),
    ...rates.map((rate, i) => text(310, yAt(i) + 57, rate === 20 ? "20 (stress)" : rate, 24, { anchor: "end" })),
    ...grid.flatMap(({ launches: count, rate, annual }) => {
      const x = xAt(launches.indexOf(count));
      const y = yAt(rates.indexOf(rate));
      const share = annual / max;
      const pale = [238, 247, 251];
      const dark = [26, 78, 116];
      const rgb = pale.map((start, i) => Math.round(start + (dark[i] - start) * share));
      const match = paired.find(row => row.launches === count && row.rate === rate && row.name !== "Stress");
      const labelColor = share > 0.65 ? "#fff" : ink;
      const cell = [
        rect(x, y, 298, 96, `rgb(${rgb.join(",")})`),
        text(x + 149, y + (match ? 51 : 61), display(annual), 37, { bold: true, anchor: "middle", color: labelColor }),
      ];
      if (match) {
        cell.push(rect(x + 3, y + 3, 292, 90, "none", match.color, 6));
        cell.push(text(x + 149, y + 79, match.name, 20, { bold: true, anchor: "middle", color: labelColor }));
      }
      return cell;
    }),
  ];
  return frame("2027 sensitivity by launch count and impact",
    "All twelve hypothetical combinations. Outlined cells label the low, middle and high paired scenarios.",
    marks, [`Cells show annual modeled affected flight instances. Hypothetical inputs use a ${traffic} traffic multiplier.`, countSources]);
}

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

function writeCsv(target, header, rows) {
  const field = value => {
    const fieldText = String(value);
    return /[",\r\n]/.test(fieldText) ? `"${fieldText.replaceAll('"', '""')}"` : fieldText;
  };
  const data = [header, ...rows].map(row => row.map(field).join(",")).join("\n") + "\n";
  return fs.writeFile(target, data, { flag: "wx" });
}

async function main() {
  if (process.argv.length !== 3) throw new Error("Usage: node generate.cjs NEW_OUTPUT_DIRECTORY");
  const output = path.resolve(process.argv[2]);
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
  const trafficMilli = Math.round(traffic * 1000);
  assert.equal(trafficMilli / 1000, traffic);
  const annual = (count, rate) => count * rate * trafficMilli / 1000;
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
    const km = Math.round(nm * 100) * 1852 / 100000;
    return { name: ["Low benchmark", "Middle benchmark", "High benchmark"][i],
      day: benchmarkDays[i], nm, km, color: i === 1 ? blue : gray };
  });
  const context = ["FY2024", "FY2025"].map(year => ({
    year, west: get("licensed_vandenberg", year),
    cape: get("licensed_cape", year), kennedy: get("licensed_kennedy", year),
  }));
  const baseline = annual(launches[0], rates[1]);
  assert.deepEqual(paired.map(row => row.annual), [83.476, 463.190, 1018, 2036]);
  assert.deepEqual(grid.map(row => row.annual), [83.476, 92.638, 101.800, 417.380, 463.190, 509, 834.760, 926.380, 1018, 1669.520, 1852.760, 2036]);
  assert.deepEqual(legacy.map(row => row.annual), [333.904, 1296.932, 3664.800]);
  assert.equal(breakEven[2].reduction, 18);
  for (const row of breakEven) assert.equal(Number(annual(row.launches, row.rate).toFixed(3)), baseline);
  assert.deepEqual(distance.map(row => row.km), [6.46348, 17.39028, 34.55832]);
  assert.deepEqual(context.map(row => [row.west, row.cape + row.kennedy]), [[41, 78], [61, 102]]);

  const growthPercent = 100 * (context[1].west - context[0].west) / context[0].west;
  assert.equal(Math.round(growthPercent), 49);

  const figures = {
    "01_annual_affected_flight_instances": annualFigure(paired.slice(0, 3), false, traffic),
    "02_annual_with_stress_case": annualFigure(paired, true, traffic),
    "03_sensitivity_heatmap": heatmap(grid, launches, rates, paired, traffic),
    "04_break_even_18_percent": breakEvenFigure(breakEven, baseline, traffic, false),
    "04b_break_even_comparison": breakEvenFigure(breakEven, baseline, traffic, true),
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
    "07_worked_middle_case": frame("The 2027 middle scenario",
      "91 Falcon launches times 5 assumed affected instances per launch times 1.018 equals about 463 modeled affected flight instances per year.",
      [
        ...[
          [190, paired[1].launches, "Falcon launches"],
          [510, paired[1].rate, "Assumed per launch"],
          [830, traffic, "Traffic multiplier"],
          [1175, display(paired[1].annual), "Modeled instances per year"],
        ].flatMap(([x, value, caption], i) => [
          text(x, 392, value, 66, { bold: true, anchor: "middle", color: i === 3 ? blue : ink }),
          text(x, 448, caption, 24, { anchor: "middle", color: muted }),
        ]),
        ...[[350, "×"], [670, "×"], [995, "≈"]].map(([x, sign]) => text(x, 392, sign, 45, { anchor: "middle" })),
      ], ["Hypothetical Vandenberg example.", countSources]),
    "08_launch_growth_context": barPlot({
      title: `Vandenberg licensed launches rose about ${display(growthPercent)}%`,
      description: "Vandenberg FAA-licensed launches rose from 41 to 61 between FY2024 and FY2025. Cape Canaveral plus Kennedy rose from 78 to 102.",
      axisLabel: "FAA-licensed launches",
      ticks: [0, 30, 60, 90, 120],
      groups: context.map(({ year, west, cape, kennedy }) => ({
        label: year,
        bars: [{ value: west, color: blue }, { value: cape + kennedy, color: gray }],
      })),
      legend: [{ x: 415, label: "Vandenberg SFB", color: blue }, { x: 725, label: "Cape Canaveral + Kennedy", color: gray }],
      notes: ["U.S. federal fiscal years. Includes all licensed operators and excludes reentries.",
        "Source: FAA Commercial Space Forecast FY2025–2045, p. 44, and FY2026–2046, pp. 48–49."],
    }),
  };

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
