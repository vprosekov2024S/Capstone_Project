// Standalone deterministic figures. The empirical predictor is independent.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const sharp = require("sharp");

const source = path.join(__dirname, "csv", "impact_prediction_assumptions.csv");
const navy = "#163247";
const muted = "#455f6e";
const teal = "#087e81";
const neutral = "#58788a";
const gold = "#b76527";
const paper = "#f4f8fa";
const light = "#d0e0e6";
const display = value => Math.round(value).toLocaleString("en-US");
const escapeXml = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

function text(x, y, value, size, { color = navy, bold = false, centered = false } = {}) {
  return `<text x="${x}" y="${y}" font-size="${size}" fill="${color}" font-weight="${bold ? 700 : 400}" text-anchor="${centered ? "middle" : "start"}">${escapeXml(value)}</text>`;
}

function rectangle(x, y, width, height, fill, stroke = "none") {
  return `<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="8" fill="${fill}" stroke="${stroke}" stroke-width="3"/>`;
}

function line(x1, y1, x2, y2, color = light) {
  return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="2"/>`;
}

function frame(title, subtitle, marks, takeaway, note) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="810" viewBox="0 0 1440 810" role="img" aria-labelledby="title desc">
<title id="title">${escapeXml(title)}</title>
<desc id="desc">${escapeXml(`${subtitle}. ${takeaway}`)}</desc>
<rect width="1440" height="810" fill="${paper}"/>
<g font-family="Segoe UI, Arial, sans-serif">
${text(70, 96, title, 51, { bold: true })}
${text(72, 147, subtitle, 25, { color: muted })}
${marks.join("\n")}
${line(72, 665, 1368, 665)}
${text(72, 716, takeaway, 30, { bold: true })}
${text(72, 761, note, 22, { color: muted })}
</g>
</svg>
`;
}

function horizontalBars(rows, maximum, axisLabel) {
  const chartLeft = 430;
  const barWidth = 655;
  const step = rows.length === 4 ? 94 : 116;
  const top = rows.length === 4 ? 250 : 267;
  return [
    text(chartLeft, 219, axisLabel, 25, { bold: true }),
    line(chartLeft, top - 5, chartLeft, top + step * (rows.length - 1) + 61),
    ...rows.map(({ name, sub, value, label, color }, i) => {
      const y = top + step * i;
      const width = value / maximum * barWidth;
      return [
        text(73, y + 24, name, 27, { bold: true }),
        text(74, y + 53, sub, 22, { color: muted }),
        rectangle(chartLeft, y, width, 60, color),
        text(chartLeft + width + 17, y + 42, label, 29, { bold: true }),
      ].join("\n");
    }),
  ];
}

function annualFigure(rows, stress) {
  const bars = rows.map(({ name, launches, rate, annual, color }) => ({
    name,
    sub: `${launches} launches × ${rate} per launch`,
    value: annual,
    label: display(annual),
    color,
  }));
  return frame(
    stress ? "What if 20 flight instances were affected?" : "Three conditional scenarios for 2027",
    "Vandenberg Falcon launches  •  Hypothetical per-launch impacts  •  Traffic factor ×1.018",
    horizontalBars(bars, stress ? 2150 : 1100, "Modeled affected flight instances per year"),
    stress ? "At 100 launches, doubling the assumed impact doubles the annual tally."
      : "The middle case gives about 463 modeled flight instances.",
    stress ? "Stress and high use the same 100 launches. The stress input probes sensitivity."
      : "The cases vary launch cadence and assumed impact together. Counts are rounded for display.",
  );
}

function heatmap(grid, launches, rates) {
  const darkest = [15, 89, 98];
  const lightest = [231, 244, 245];
  const max = Math.max(...grid.map(row => row.annual));
  const xAt = i => 435 + i * 292;
  const yAt = i => 270 + i * 92;
  const marks = [
    text(867, 205, "Falcon launches in 2027", 26, { bold: true, centered: true }),
    text(73, 251, "Hypothetical impact per launch", 24, { bold: true }),
    ...launches.map((count, i) => text(xAt(i) + 140, 250, count, 27, { bold: true, centered: true })),
    ...rates.map((rate, i) => text(73, yAt(i) + 51, `${rate} flight instance${rate === 1 ? "" : "s"}${rate === 20 ? " (stress)" : ""}`, 27)),
    ...grid.map(({ launches: count, rate, annual }) => {
      const x = xAt(launches.indexOf(count));
      const y = yAt(rates.indexOf(rate));
      const share = annual / max;
      const color = lightest.map((start, i) => Math.round(start + (darkest[i] - start) * share));
      const highlight = rate === 5 && count === 91;
      return rectangle(x, y, 280, 80, `rgb(${color.join(",")})`, highlight ? navy : "none") +
        text(x + 140, y + 55, display(annual), 40, { bold: true, centered: true, color: share > 0.72 ? "#ffffff" : navy });
    }),
  ];
  return frame("What changes the 2027 flight tally?",
    "Modeled affected flight instances per year  •  Hypothetical inputs  •  Traffic factor ×1.018",
    marks, "At 91 launches, one more assumed instance per launch adds about 93 per year.",
    "Read across to vary cadence. Read down to vary assumed impact. Darker cells show larger tallies.");
}

function comparison(groups, { title, subtitle, axisLabel, scale, labels, takeaway, note }) {
  const plotTop = 228;
  const plotBottom = 531;
  const plotLeft = 125;
  const plotRight = 1338;
  const groupWidth = (plotRight - plotLeft) / groups.length;
  const yAt = value => plotBottom - value / scale.at(-1) * (plotBottom - plotTop);
  const marks = [
    text(plotLeft, 191, axisLabel, 23, { bold: true }),
    ...scale.map(tick => line(plotLeft, yAt(tick), plotRight, yAt(tick))),
    ...scale.map(tick => text(72, yAt(tick) + 7, display(tick), 18, { color: muted })),
    ...groups.flatMap(({ name, sub, values }, i) => {
      const center = plotLeft + (i + 0.5) * groupWidth;
      return [
        ...values.flatMap((value, index) => {
          const x = center + (index === 0 ? -99 : 9);
          const y = yAt(value);
          return [
            rectangle(x, y, 90, plotBottom - y, index === 0 ? neutral : teal),
            text(x + 45, y - 12, display(value), 25, { bold: true, centered: true }),
          ];
        }),
        text(center, 568, name, 25, { bold: true, centered: true }),
        text(center, 598, sub, 21, { color: muted, centered: true }),
      ];
    }),
    rectangle(403, 623, 23, 18, neutral), text(438, 640, labels[0], 20),
    rectangle(751, 623, 23, 18, teal), text(786, 640, labels[1], 20),
  ];
  return frame(title, subtitle, marks, takeaway, note);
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
      rate: rates[i], annual: annual(count, rates[i]), color: i === 3 ? gold : teal };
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
      day: benchmarkDays[i], nm, km, color: i === 1 ? teal : neutral };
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

  const figures = {
    "01_annual_affected_flight_instances": annualFigure(paired.slice(0, 3), false),
    "02_annual_with_stress_case": annualFigure(paired, true),
    "03_sensitivity_heatmap": heatmap(grid, launches, rates),
    "04_break_even_18_percent": frame("More launches can mean the same annual impact",
      "2027 break-even example  •  Hypothetical rates  •  Same traffic factor ×1.018",
      horizontalBars(breakEven.map(({ launches: count, rate, reduction }, i) => ({
        name: `${count} launches`, sub: i === 0 ? "Reference case" : `${Number(reduction.toFixed(1))}% lower per launch`,
        value: rate, label: rate.toFixed(2), color: i === 2 ? teal : neutral,
      })), 5.3, "Flight instances per launch needed to hold the annual tally constant"),
      "At 100 launches, an 18% lower rate matches the 82-launch tally of about 417.",
      "Dynamic launch windows can reduce exposure. The 18% is a mathematical threshold."),
    "05_distance_benchmarks": frame("How far could a rerouted flight detour?",
      "FAA 2015 simulations  •  Selected modeled-day averages  •  Separate from the 2027 count scenarios",
      horizontalBars(distance.map(({ name, day, nm, km, color }) => ({
        name, sub: `Day ${day} · ${nm.toFixed(2)} NM`,
        value: km, label: `${km.toFixed(2)} km`, color,
      })), 39, "Modeled extra distance per rerouted flight"),
      "The middle benchmark includes traffic from Hawaii, Australia and New Zealand.",
      "Source: FAA DOT/FAA/TC-TN15/14, Figure 8. Each mean pools rerouted flights on a simulated day."),
    "06_original_vs_updated_counts": comparison(paired.slice(0, 3).map((row, i) => ({
      name: `${row.launches} launches`, sub: `${legacy[i].rate} → ${row.rate} assumed instances per launch`,
      values: [legacy[i].annual, row.annual],
    })), {
      title: "The assumed impact drives the difference",
      subtitle: "Original and updated conditional cases  •  Same 2027 launch counts and traffic factor",
      axisLabel: "Modeled affected flight instances per year", scale: [0, 1000, 2000, 3000, 4000],
      labels: ["Original reconstructed case", "Updated hypothetical case"],
      takeaway: "The revised count reflects a change in assumptions.",
      note: "Original impact settings were 4, 14 and 36. Updated settings are 1, 5 and 10.",
    }),
    "07_worked_middle_case": frame("How the middle case adds up",
      "A worked 2027 example  •  Hypothetical affected-flight rate",
      [
        ...[[80, "91", "Falcon launches"], [459, "5", "Instances per launch"], [838, "1.018", "Traffic factor"]].flatMap(([x, value, caption]) => [
          rectangle(x, 253, 313, 167, "#e0eeef"),
          text(x + 156.5, 338, value, 55, { bold: true, centered: true }),
          text(x + 156.5, 388, caption, 23, { centered: true }),
        ]),
        ...[426, 805].map(x => text(x, 355, "×", 41, { bold: true, centered: true })),
        text(80, 539, "≈463", 58, { bold: true, color: teal }),
        text(261, 537, "modeled affected flight instances in 2027", 35, { bold: true }),
      ],
      "At five instances per launch, 91 launches give 455 before the traffic adjustment.",
      "Applying 1.8% traffic growth once gives 463.19 modeled instances."),
    "08_launch_growth_context": comparison(context.map(({ year, west, cape, kennedy }) => ({
      name: year, sub: "U.S. federal fiscal year", values: [west, cape + kennedy],
    })), {
      title: "Licensed launches increased at both coasts",
      subtitle: "FAA site counts  •  All licensed operators  •  Reentries excluded",
      axisLabel: "FAA-licensed launches", scale: [0, 30, 60, 90, 120],
      labels: ["Vandenberg SFB", "Cape Canaveral + Kennedy"],
      takeaway: "Vandenberg went from 41 to 61 licensed launches in one fiscal year.",
      note: "Source: FAA Aerospace Forecast commercial space chapters, FY2024 and FY2025 results.",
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
