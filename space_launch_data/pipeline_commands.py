"""One registry for optional analysis commands; unrelated stages stay unimported."""
from dataclasses import dataclass
from importlib import import_module
import sys


@dataclass(frozen=True)
class Command:
    """Metadata mapping a pipeline CLI subcommand name to its module entrypoint and help string."""
    name: str
    module: str
    entrypoint: str
    help: str


# Central command registry; modules are imported lazily on selection to keep CLI startup isolated.
COMMANDS = (
    Command('published-analysis', 'published_window_analysis', 'run', 'Observed published-window routing comparisons; no causal attribution'),
    Command('diagnose-routing', 'launch_mechanisms', 'run', 'Locate route differences and assess published-footprint/context evidence'),
    Command('circling-review', 'circling_analysis', 'run', 'Review circling geometry and fixed-segment distance sensitivity'),
    Command('progress-review', 'progress_review', 'run', 'Memo progress report and airport-circling presentation audit'),
    Command('coastal-feasibility', 'coastal_feasibility', 'run', 'Audit national-route coastal gates without bridging missing oceanic tracks'),
    Command('source-jump-review', 'jump_source_review', 'run', 'Trace rejected speed links through original IFF and processing stages'),
    Command('coastal-weather-review', 'coastal_weather_review', 'run', 'Review endpoint surface weather for fixed national coastal journeys'),
    Command('plan-route-review', 'plan_route_review', 'run', 'Audit recorded flight-plan route text and UTC receipt chronology'),
    Command('coastal-study-review', 'coastal_study_review', 'run', 'Map dated routes, check source corroboration/context, and recompute fixed comparisons'),
    Command('two-flight-case-study', 'two_flight_case_study', 'run', 'Trace two published-overlap cases with received route messages and different-provider positions'),
    Command('expansion-readiness', 'expansion_readiness', 'run', 'Compare completed launch-day calendars and audit next-month public data and track-sample readiness'),
    Command('filter-pacific-routes', 'filter_pacific_routes', 'run', 'Export conservative national LAX/Hawaii source scopes without a geographic screen'),
    Command('prepare-pacific-months', 'prepare_pacific_months', 'run', 'Acquire/import, clean and filter explicit extra months while preserving missing source evidence'),
    Command('expanded-pacific-review', 'pacific_expanded_review', 'run', 'Match new-month Pacific journeys, measure coastal segments and review fixed published FAA planning windows'),
    Command('pacific-lax-clock-review', 'pacific_lax_clock_review', 'run', 'Review the scheduled LAX endpoint clock using preserved matching, fixed controls and FAA planning records'),
    Command('prepare-pacific-case-validation', 'pacific_case_validation', 'prepare', 'Prepare all five fixed candidate cases for measurement, source and weather checks'),
    Command('validate-pacific-cases', 'pacific_case_evidence', 'finish', 'Review five fixed cases with cached wind/advisory evidence, source accuracy and optional published boundaries'),
    Command('recover-pacific-archived-notices', 'pacific_archived_notices', 'recover', 'Parse captured third-party CARF/ICAO source transcriptions without inferring activation'),
    Command('pacific-evidence-followup', 'pacific_evidence_followup', 'run', 'Narrow fixed-case published-polygon timing requests and audit source-format headers; no activation inferred'),
    Command('pacific-cohort-evidence', 'pacific_cohort_evidence', 'run', 'Audit all original primary targets and fixed control dates using local evidence; preserve missing cases'),
    Command('pacific-endpoint-review', 'pacific_endpoint_review', 'run', 'Diagnose all original endpoint failures, recorded plans and declared common-section feasibility without changing original comparisons'),
    Command('pacific-case-studies', 'pacific_case_studies', 'run', 'Map every published-polygon crossing journey with original controls, partial mission components and native-date timelines'),
    Command('pacific-weather-traffic', 'pacific_weather_traffic', 'run', 'Review native-date model weather and captured FAA traffic context for all original case studies without approving or replacing controls'),
    Command('literature-scenarios', 'literature_scenarios', 'run', 'Compute clearly labeled Low/Medium/High 2027 impact estimates from external published literature sources'),
    Command('pacific-gate-placebo', 'pacific_gate_placebo', 'run', 'Test 121W gate-crossing latitude shifts against non-launch control placebos and mission-clustered permutations'),
)
BY_NAME = {command.name: command for command in COMMANDS}


def register_commands(subparsers, argv=None):
    """Global help lists all commands; only the selected command loads its args."""
    tokens = list(sys.argv[1:] if argv is None else argv)
    selected = tokens[0] if tokens else None
    for command in COMMANDS:
        parser = subparsers.add_parser(command.name, help=command.help)
        # Only register subcommand flags for the selected command so unrelated stages stay unimported.
        if command.name == selected:
            import_module(command.module).add_arguments(parser)


def dispatch(args):
    """Look up `args.command` in the registry and invoke its entrypoint, returning True if handled."""
    command = BY_NAME.get(args.command)
    if command is None:
        return False
    getattr(import_module(command.module), command.entrypoint)(args)
    return True
