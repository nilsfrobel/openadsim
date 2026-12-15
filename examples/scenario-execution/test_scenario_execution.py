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


class ResultTest(TempRootTest):
    """result.json for every outcome of run_scenario, with Docker replaced."""

    def run_scenario(
        self,
        *argv: str,
        up=0,
        logs=0,
        validate_error=None,
        map_environment=None,
        bag_files=("metadata.yaml", "bag_0.mcap"),
    ):
        """Run run_scenario once.

        Returns (result.json content or None, run folder or None, raised
        exception or None, whether result.json existed during the clean-up).
        """
        scenario = self.scenario()
        executor = make_executor(*argv)
        state = {"folder": None, "result_during_cleanup": None}

        def fake_map(scenario_file, environment):
            environment.update(map_environment or {"MAP": "campus"})
            return se.MapSelection("map")

        def fake_up(environment, label, compose_log):
            state["folder"] = compose_log.parent
            compose_log.write_text("compose output\n", encoding="utf-8")
            if environment["BAG_DIRECTORY"]:
                name = environment["BAG_NAME"] or "x/rosbag2_test"
                bag = se.ROOT_DIR / environment["BAG_DIRECTORY"] / name
                bag.mkdir(parents=True)
                for file_name in bag_files:
                    (bag / file_name).write_text("x", encoding="utf-8")
            if isinstance(up, BaseException):
                raise up
            return up

        def fake_logs(environment, label):
            (se.ROOT_DIR / environment["DATA_DIRECTORY"] / "scenario.log").write_text(
                "runner output\n", encoding="utf-8"
            )
            return logs

        def fake_cleanup(environment, label):
            folder = se.ROOT_DIR / environment["DATA_DIRECTORY"]
            state["folder"] = folder
            state["result_during_cleanup"] = (folder / "result.json").exists()

        raised = None
        with (
            mock.patch.object(executor, "resolve_map", side_effect=fake_map),
            mock.patch.object(executor, "resolve_lanelet", return_value="lanelet"),
            mock.patch.object(
                se, "validate_scenario_compatibility", side_effect=validate_error
            ),
            mock.patch.object(executor, "run_compose_scenario", side_effect=fake_up),
            mock.patch.object(executor, "save_scenario_logs", side_effect=fake_logs),
            mock.patch.object(executor, "cleanup_containers", side_effect=fake_cleanup),
        ):
            try:
                executor.run_scenario(scenario, 1, 1)
            except BaseException as error:  # noqa: BLE001 - returned to the test
                raised = error

        folder = state["folder"]
        result_file = folder / "result.json" if folder else None
        result = (
            json.loads(result_file.read_text(encoding="utf-8"))
            if result_file and result_file.is_file()
            else None
        )
        return result, folder, raised, state["result_during_cleanup"]

    def test_completed(self):
        result, folder, raised, during_cleanup = self.run_scenario(
            "-b", "--scenario", "scenarios/x.xosc",
            "--output-dir", "out", "--bag-name", "sim_1",
        )
        self.assertIsNone(raised)
        self.assertEqual(folder, self.root / "out")
        self.assertFalse(during_cleanup)
        self.assertEqual(
            list(result),
            [
                "format_version", "scenario", "executed_scenario", "status",
                "error", "runner_exit_code", "criteria", "started_at",
                "duration_sec", "map", "import", "bag", "files",
            ],
        )
        self.assertEqual(result["format_version"], 1)
        self.assertEqual(result["scenario"], "../scenarios/x.xosc")
        self.assertEqual(result["executed_scenario"], "../scenarios/x.xosc")
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["error"])
        self.assertEqual(result["runner_exit_code"], 0)
        self.assertEqual(result["criteria"], [])
        started_at = se.datetime.fromisoformat(result["started_at"])
        self.assertIsNotNone(started_at.tzinfo)
        self.assertGreaterEqual(result["duration_sec"], 0)
        self.assertEqual(result["map"], "campus")
        self.assertIsNone(result["import"])
        self.assertEqual(result["bag"], "bags/sim_1")
        self.assertEqual(
            result["files"],
            [
                "bags/sim_1/bag_0.mcap",
                "bags/sim_1/metadata.yaml",
                "compose.log",
                "environment.json",
                "scenario.log",
            ],
        )

    def test_runner_failed(self):
        result, _, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out", up=1
        )
        self.assertIsInstance(raised, se.subprocess.CalledProcessError)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], "Scenario runner exited with code 1")
        self.assertEqual(result["runner_exit_code"], 1)

    def test_logs_not_collected(self):
        result, _, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out", logs=3
        )
        self.assertIsInstance(raised, se.subprocess.CalledProcessError)
        self.assertEqual(result["status"], "error")
        self.assertEqual(
            result["error"], "Could not collect scenario logs (exit code 3)"
        )
        self.assertEqual(result["runner_exit_code"], 0)

    def test_interrupted(self):
        result, _, raised, during_cleanup = self.run_scenario(
            "-b", "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            "--bag-name", "sim_1", up=KeyboardInterrupt(),
        )
        self.assertIsInstance(raised, KeyboardInterrupt)
        self.assertFalse(during_cleanup)
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(result["error"], "Interrupted")
        self.assertIsNone(result["runner_exit_code"])
        self.assertEqual(result["bag"], "bags/sim_1")

    def test_error_before_the_runner(self):
        result, folder, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            validate_error=se.ScenarioExecutionError("Scenario validation failed: x"),
        )
        self.assertIsInstance(raised, se.ScenarioExecutionError)
        self.assertEqual(folder, self.root / "out")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], "Scenario validation failed: x")
        self.assertIsNone(result["runner_exit_code"])
        self.assertEqual(result["map"], "campus")
        self.assertEqual(result["files"], [])

    def test_custom_opendrive_map(self):
        result, _, _, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            map_environment={"MAP": "", "CUSTOM_OPENDRIVE": "scenarios/x.xodr"},
        )
        self.assertEqual(result["map"], "../scenarios/x.xodr")

    def test_incomplete_bag(self):
        result, _, _, _ = self.run_scenario(
            "-b", "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            "--bag-name", "sim_1", bag_files=("bag_0.mcap",),
        )
        self.assertIsNone(result["bag"])
        self.assertIn("bags/sim_1/bag_0.mcap", result["files"])

    def test_default_run_folder(self):
        result, folder, raised, _ = self.run_scenario("-b")
        self.assertIsNone(raised)
        self.assertEqual(
            folder.parent, self.root / "examples/scenario-execution/scenario-data"
        )
        self.assertEqual(result["scenario"], "../../../../scenarios/x.xosc")
        self.assertEqual(result["bag"], "bags/x/rosbag2_test")

    def test_compose_log_on_failure_deleted_after_success(self):
        result, folder, _, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            "--compose-log", "on-failure",
        )
        self.assertEqual(result["status"], "completed")
        self.assertFalse((folder / "compose.log").exists())
        self.assertNotIn("compose.log", result["files"])

    def test_compose_log_on_failure_kept_after_error(self):
        result, folder, _, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            "--compose-log", "on-failure", up=1,
        )
        self.assertEqual(result["status"], "error")
        self.assertTrue((folder / "compose.log").is_file())
        self.assertIn("compose.log", result["files"])

    def test_compose_log_always_kept(self):
        result, folder, _, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out"
        )
        self.assertEqual(result["status"], "completed")
        self.assertIn("compose.log", result["files"])

    def test_write_error_logged(self):
        (self.root / "out" / "result.json").mkdir(parents=True)
        with self.assertLogs(se.LOGGER, "ERROR") as logs:
            _, _, raised, _ = self.run_scenario(
                "--scenario", "scenarios/x.xosc", "--output-dir", "out"
            )
        self.assertIsNone(raised)
        self.assertIn("Could not write result.json", logs.output[-1])


class ComposeLogOptionTest(unittest.TestCase):
    def test_default(self):
        self.assertEqual(parse("-c", "config.json").compose_log, "always")

    def test_on_failure(self):
        args = parse("-c", "config.json", "--compose-log", "on-failure")
        self.assertEqual(args.compose_log, "on-failure")

    def test_invalid_value(self):
        with mock.patch.object(sys, "stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                parse("-c", "config.json", "--compose-log", "never")
        self.assertEqual(raised.exception.code, 2)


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
