"""Tests for scenario-execution.py (loaded with importlib: the file name has a hyphen)."""

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "scenario-execution.py"
SPEC = importlib.util.spec_from_file_location("scenario_execution", SCRIPT)
se = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(se)

PROFILES = "carla,no-environment,automated-testing,no-perception,planning"
NEW_NAMES = (
    "BAG_NAME",
    "BAG_HOST_DIRECTORY",
    "SCENARIOS_HOST_DIRECTORY",
    "RESULTS_HOST_DIRECTORY",
)


def parse(*argv: str):
    """Parse the given command line with the script's parser.

    Returns the argparse namespace. Raises SystemExit on invalid arguments.
    """
    with mock.patch.object(sys, "argv", ["scenario-execution.py", *argv]):
        return se.parse_args()


def make_executor(*argv: str, environ=None, config_env=None):
    """Build a ScenarioExecutor for the given arguments and environments.

    Returns the executor. The host environment is replaced by environ.
    """
    args = parse("-c", "config.json", *argv)
    environment = {"COMPOSE_PROFILES": PROFILES, **(config_env or {})}
    config = se.Config(environment=environment, rules=[])
    with mock.patch.dict(os.environ, environ or {}, clear=True):
        return se.ScenarioExecutor(args, Path("config.json"), config)


class TempRootTest(unittest.TestCase):
    """Base class: ROOT_DIR points to an empty temporary repository folder."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        patcher = mock.patch.object(se, "ROOT_DIR", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def scenario(self, name: str = "x.xosc") -> Path:
        """Create an empty scenario file below scenarios/ and return its path."""
        path = self.root / "scenarios" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<OpenSCENARIO/>\n", encoding="utf-8")
        return path


class ParseArgsTest(unittest.TestCase):
    def test_defaults_without_new_options(self):
        args = parse("-c", "config.json")
        self.assertEqual(args.scenario_folder, se.DEFAULT_SCENARIO_FOLDER)
        self.assertEqual(args.scenario_filter, se.DEFAULT_SCENARIO_FILTER)
        self.assertIsNone(args.scenario)
        self.assertIsNone(args.output_dir)
        self.assertIsNone(args.bag_name)
        self.assertIsNone(args.project_name)

    def test_folder_and_filter_still_work(self):
        args = parse("-c", "config.json", "-d", "scenarios/a", "-f", "*b.xosc")
        self.assertEqual(args.scenario_folder, "scenarios/a")
        self.assertEqual(args.scenario_filter, "*b.xosc")

    def test_all_new_options(self):
        args = parse(
            "-c", "config.json", "-b",
            "--scenario", "scenarios/x.xosc",
            "--output-dir", "/data/run",
            "--bag-name", "sim_1",
            "--project-name", "rec2scenario",
        )
        self.assertEqual(args.scenario, "scenarios/x.xosc")
        self.assertEqual(args.output_dir, "/data/run")
        self.assertEqual(args.bag_name, "sim_1")
        self.assertEqual(args.project_name, "rec2scenario")

    def test_bag_name_with_op_conversion(self):
        self.assertEqual(parse("-c", "c.json", "-o", "--bag-name", "b").bag_name, "b")

    def assert_parse_error(self, message: str, *argv: str):
        stderr = io.StringIO()
        with mock.patch.object(sys, "stderr", stderr):
            with self.assertRaises(SystemExit) as raised:
                parse("-c", "config.json", *argv)
        self.assertEqual(raised.exception.code, 2)
        self.assertIn(message, stderr.getvalue())

    def test_scenario_with_folder(self):
        self.assert_parse_error(
            "--scenario cannot be combined with -d or -f",
            "--scenario", "x.xosc", "-d", "scenarios",
        )

    def test_scenario_with_filter(self):
        self.assert_parse_error(
            "--scenario cannot be combined with -d or -f",
            "--scenario", "x.xosc", "-f", "*.xosc",
        )

    def test_output_dir_without_scenario(self):
        self.assert_parse_error("--output-dir requires --scenario", "--output-dir", "out")

    def test_bag_name_without_recording(self):
        self.assert_parse_error("--bag-name requires -b or -o", "--bag-name", "b")


class ConfigTest(unittest.TestCase):
    def test_new_names_are_script_managed(self):
        for name in NEW_NAMES:
            with self.subTest(name=name):
                with self.assertRaisesRegex(se.ConfigError, "managed by"):
                    se.validate_environment({name: "x"}, "env")


class ComposeCommandTest(TempRootTest):
    def test_without_project_name(self):
        self.assertEqual(make_executor().compose_command(), list(se.COMPOSE_COMMAND))

    def test_with_project_name(self):
        executor = make_executor("--project-name", "rec2scenario")
        self.assertEqual(
            executor.compose_command(),
            [*se.COMPOSE_COMMAND, "-p", "rec2scenario"],
        )

    def test_compose_calls_use_project_name(self):
        executor = make_executor("--project-name", "rec2scenario")
        with mock.patch.object(se, "run_command") as run_command:
            executor.cleanup_containers({}, "label")
        commands = [call.args[0] for call in run_command.call_args_list]
        self.assertEqual(
            commands,
            [
                [*se.COMPOSE_COMMAND, "-p", "rec2scenario", "kill"],
                [*se.COMPOSE_COMMAND, "-p", "rec2scenario", "down"],
            ],
        )

    def test_up_uses_project_name(self):
        executor = make_executor("--project-name", "rec2scenario")
        process = mock.Mock()
        process.wait.return_value = 0
        with mock.patch.object(se.subprocess, "Popen", return_value=process) as popen:
            return_code = executor.run_compose_scenario(
                {}, "label", self.root / "compose.log"
            )
        self.assertEqual(return_code, 0)
        self.assertEqual(
            popen.call_args.args[0][: len(se.COMPOSE_COMMAND) + 3],
            [*se.COMPOSE_COMMAND, "-p", "rec2scenario", "up"],
        )

    def test_compose_log_path_in_log(self):
        process = mock.Mock()
        process.wait.return_value = 0
        compose_log = self.root / "out" / "compose.log"
        compose_log.parent.mkdir()
        for argv, expected in (
            ((), "compose_log=out/compose.log"),
            (("--scenario", "x.xosc", "--output-dir", "out"), f"compose_log={compose_log}"),
        ):
            with self.subTest(argv=argv):
                executor = make_executor(*argv)
                with (
                    mock.patch.object(se.subprocess, "Popen", return_value=process),
                    self.assertLogs(se.LOGGER, "INFO") as logs,
                ):
                    executor.run_compose_scenario({}, "label", compose_log)
                self.assertIn(expected, logs.output[0])


class DockerUserTest(TempRootTest):
    def test_set_with_output_dir(self):
        executor = make_executor("--scenario", "x.xosc", "--output-dir", "out")
        self.assertEqual(executor.base_environment["DOCKER_UID"], str(os.getuid()))
        self.assertEqual(executor.base_environment["DOCKER_GID"], str(os.getgid()))

    def test_host_values_kept(self):
        executor = make_executor(
            "--scenario", "x.xosc", "--output-dir", "out",
            environ={"DOCKER_UID": "1234", "DOCKER_GID": "5678"},
        )
        self.assertEqual(executor.base_environment["DOCKER_UID"], "1234")
        self.assertEqual(executor.base_environment["DOCKER_GID"], "5678")

    def test_config_values_kept(self):
        executor = make_executor(
            "--scenario", "x.xosc", "--output-dir", "out",
            config_env={"DOCKER_UID": "1234"},
        )
        self.assertEqual(executor.base_environment["DOCKER_UID"], "1234")
        self.assertEqual(executor.base_environment["DOCKER_GID"], str(os.getgid()))

    def test_empty_values_replaced(self):
        executor = make_executor(
            "--scenario", "x.xosc", "--output-dir", "out",
            environ={"DOCKER_UID": "", "DOCKER_GID": ""},
        )
        self.assertEqual(executor.base_environment["DOCKER_UID"], str(os.getuid()))
        self.assertEqual(executor.base_environment["DOCKER_GID"], str(os.getgid()))

    def test_unchanged_without_output_dir(self):
        executor = make_executor("--scenario", "x.xosc")
        self.assertNotIn("DOCKER_UID", executor.base_environment)
        self.assertNotIn("DOCKER_GID", executor.base_environment)


class OutputDirectoryTest(TempRootTest):
    def test_relative_output_dir_from_repository_root(self):
        executor = make_executor("--scenario", "x.xosc", "--output-dir", "out")
        self.assertEqual(executor.output_directory, self.root / "out")

    def test_missing_or_empty_folder_accepted(self):
        (self.root / "empty").mkdir()
        for name in ("missing", "empty"):
            with self.subTest(name=name):
                make_executor(
                    "--scenario", "x.xosc", "--output-dir", name
                ).check_output_directory()

    def test_folder_with_content_rejected(self):
        (self.root / "full").mkdir()
        (self.root / "full" / "file").write_text("x", encoding="utf-8")
        executor = make_executor("--scenario", "x.xosc", "--output-dir", "full")
        with self.assertRaisesRegex(se.ScenarioExecutionError, "must not exist or be empty"):
            executor.check_output_directory()

    def test_file_rejected(self):
        (self.root / "file").write_text("x", encoding="utf-8")
        executor = make_executor("--scenario", "x.xosc", "--output-dir", "file")
        with self.assertRaisesRegex(se.ScenarioExecutionError, "must not exist or be empty"):
            executor.check_output_directory()

    def test_run_folder_is_output_dir(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        output = Path(outside.name).resolve() / "run_001"
        executor = make_executor("-b", "--scenario", "x.xosc", "--output-dir", str(output))
        environment = {}
        executor.prepare_output("x", environment)
        self.assertEqual(environment["DATA_DIRECTORY"], output.as_posix())
        self.assertEqual(environment["BAG_DIRECTORY"], (output / "bags").as_posix())
        self.assertEqual(environment["BAG_HOST_DIRECTORY"], (output / "bags").as_posix())
        self.assertEqual(environment["OP_DIRECTORY"], (output / "op").as_posix())
        self.assertTrue((output / "bags").is_dir())
        environment_file = executor.save_environment(environment, {"DATA_DIRECTORY"})
        self.assertEqual(environment_file, output / "environment.json")
        self.assertTrue(environment_file.is_file())

    def test_output_dir_without_bag(self):
        executor = make_executor("--scenario", "x.xosc", "--output-dir", "out")
        environment = {}
        executor.prepare_output("x", environment)
        self.assertEqual(environment["DATA_DIRECTORY"], (self.root / "out").as_posix())
        self.assertEqual(environment["BAG_DIRECTORY"], "")
        self.assertEqual(environment["BAG_HOST_DIRECTORY"], "")
        self.assertFalse((self.root / "out" / "bags").exists())

    def test_default_run_folder_unchanged(self):
        executor = make_executor("-b")
        environment = {}
        executor.prepare_output("x", environment)
        data_directory = Path(environment["DATA_DIRECTORY"])
        self.assertFalse(data_directory.is_absolute())
        self.assertEqual(data_directory.parent, Path("examples/scenario-execution/scenario-data"))
        self.assertTrue(data_directory.name.startswith("x__"))
        self.assertEqual(environment["BAG_DIRECTORY"], (data_directory / "bags").as_posix())
        self.assertEqual(environment["BAG_HOST_DIRECTORY"], "")
        self.assertTrue((self.root / data_directory / "bags").is_dir())


class RunScenarioEnvironmentTest(TempRootTest):
    HOST_VALUES = {
        "BAG_NAME": "old",
        "BAG_HOST_DIRECTORY": "/tmp/old-bags",
        "SCENARIOS_HOST_DIRECTORY": "/tmp/old-scenarios",
        "RESULTS_HOST_DIRECTORY": "/tmp/old-results",
    }

    def run_scenario(self, *argv: str) -> dict[str, str]:
        """Run run_scenario with Docker and the checker replaced.

        Returns the environment handed to docker compose up.
        """
        scenario = self.scenario()
        executor = make_executor(*argv, environ=self.HOST_VALUES)
        captured = {}

        def fake_up(environment, label, compose_log):
            captured.update(environment)
            return 0

        with (
            mock.patch.object(
                executor, "resolve_map", return_value=se.MapSelection("map")
            ),
            mock.patch.object(executor, "resolve_lanelet", return_value="lanelet"),
            mock.patch.object(se, "validate_scenario_compatibility"),
            mock.patch.object(executor, "run_compose_scenario", side_effect=fake_up),
            mock.patch.object(executor, "save_scenario_logs", return_value=0),
            mock.patch.object(executor, "cleanup_containers"),
        ):
            executor.run_scenario(scenario, 1, 1)
        return captured

    def test_bag_name_and_bag_host_directory(self):
        environment = self.run_scenario(
            "-b", "--scenario", "scenarios/x.xosc",
            "--output-dir", "out", "--bag-name", "sim_1",
        )
        self.assertEqual(environment["BAG_NAME"], "sim_1")
        self.assertEqual(
            environment["BAG_HOST_DIRECTORY"], (self.root / "out" / "bags").as_posix()
        )
        self.assertEqual(environment["SCENARIOS_HOST_DIRECTORY"], "")
        self.assertEqual(environment["RESULTS_HOST_DIRECTORY"], "")
        snapshot = json.loads(
            (self.root / "out" / "environment.json").read_text(encoding="utf-8")
        )
        for name in NEW_NAMES:
            self.assertIn(name, snapshot)

    def test_host_values_ignored_without_options(self):
        environment = self.run_scenario("-b")
        for name in NEW_NAMES:
            with self.subTest(name=name):
                self.assertEqual(environment[name], "")


class RunTest(TempRootTest):
    def test_scenario_file_missing(self):
        executor = make_executor("--scenario", "scenarios/missing.xosc")
        with self.assertRaisesRegex(se.ScenarioExecutionError, "Scenario file not found"):
            executor.run()

    def test_output_dir_with_content_stops_before_docker(self):
        self.scenario()
        (self.root / "out").mkdir()
        (self.root / "out" / "file").write_text("x", encoding="utf-8")
        executor = make_executor("--scenario", "scenarios/x.xosc", "--output-dir", "out")
        with mock.patch.object(se, "run_command") as run_command:
            with self.assertRaisesRegex(se.ScenarioExecutionError, "must not exist"):
                executor.run()
        run_command.assert_not_called()

    def test_runs_only_the_given_scenario(self):
        scenario = self.scenario("x.xosc")
        self.scenario("y.xosc")
        executor = make_executor("--scenario", "scenarios/x.xosc", "--output-dir", "out")
        with (
            mock.patch.object(se, "run_command"),
            mock.patch.object(executor, "run_scenario") as run_scenario,
        ):
            self.assertEqual(executor.run(), 0)
        run_scenario.assert_called_once_with(scenario, 1, 1)

    def test_folder_discovery_unchanged(self):
        first = self.scenario("a.xosc")
        second = self.scenario("b.xosc")
        executor = make_executor("-t", "0")
        with (
            mock.patch.object(se, "run_command"),
            mock.patch.object(executor, "run_scenario") as run_scenario,
        ):
            self.assertEqual(executor.run(), 0)
        self.assertEqual(
            run_scenario.call_args_list,
            [mock.call(first, 1, 2), mock.call(second, 2, 2)],
        )


if __name__ == "__main__":
    unittest.main()
