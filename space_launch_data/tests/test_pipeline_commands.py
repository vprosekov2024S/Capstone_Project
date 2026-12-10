"""Unit tests for lazy pipeline subcommand registration and dispatch."""
import argparse
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pipeline_commands as commands


class CommandRegistryTests(unittest.TestCase):
    """Test lazy module importing, subcommand argument binding, and builtin delegation in pipeline_commands."""
    def parser(self,argv):
        """Build an ArgumentParser registered with pipeline_commands subcommands for argv."""
        parser=argparse.ArgumentParser()
        commands.register_commands(parser.add_subparsers(dest='command',required=True),argv)
        return parser

    def test_global_help_does_not_import_analysis_dependencies(self):
        """Verify parsing --help lists registered subcommands without importing command modules."""
        # Top-level --help must stay fast and free of heavy analysis imports.
        with patch.object(commands,'import_module') as load:
            parser=self.parser(['--help'])
            with contextlib.redirect_stdout(io.StringIO()) as text, self.assertRaises(SystemExit) as result:
                parser.parse_args(['--help'])
            self.assertEqual(result.exception.code,0)
            self.assertIn('pacific-endpoint-review',text.getvalue())
        load.assert_not_called()

    def test_only_selected_command_registers_its_arguments(self):
        """Verify register_commands imports only the selected subcommand module and binds its arguments."""
        module=Mock()
        module.add_arguments.side_effect=lambda parser:parser.add_argument('--input',required=True)
        with patch.object(commands,'import_module',return_value=module) as load:
            parser=self.parser(['pacific-cohort-evidence','--input','records'])
            args=parser.parse_args(['pacific-cohort-evidence','--input','records'])
        load.assert_called_once_with('pacific_cohort_evidence')
        self.assertEqual(args.input,'records')

    def test_dispatch_preserves_nondefault_entrypoint(self):
        """Verify dispatch invokes the configured entrypoint function such as prepare instead of run."""
        # prepare-pacific-case-validation configures entrypoint='prepare' rather than default 'run'.
        module=Mock()
        with patch.object(commands,'import_module',return_value=module):
            args=argparse.Namespace(command='prepare-pacific-case-validation')
            self.assertTrue(commands.dispatch(args))
        module.prepare.assert_called_once_with(args)
        module.run.assert_not_called()

    def test_builtin_commands_are_left_to_the_unified_runner(self):
        """Verify dispatch returns False for builtin commands without importing extension modules."""
        with patch.object(commands,'import_module') as load:
            self.assertFalse(commands.dispatch(argparse.Namespace(command='run')))
            self.assertFalse(commands.dispatch(argparse.Namespace(command='plan')))
        load.assert_not_called()

    def test_registry_names_are_unique_and_do_not_shadow_builtins(self):
        """Verify registered command names are unique and exclude builtin runner command names."""
        # BY_NAME must match COMMANDS length with no collisions against pipeline.py builtins.
        self.assertEqual(len(commands.BY_NAME),len(commands.COMMANDS))
        self.assertFalse({'run','plan'}&set(commands.BY_NAME))


if __name__=='__main__':unittest.main()
