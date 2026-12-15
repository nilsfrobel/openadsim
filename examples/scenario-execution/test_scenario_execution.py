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
NEW_NAMES = ("BAG_NAME",)
RUNNER_FILE = "scenario-generation_rts2026-12-15-14-14-00.json"


def criterion(name: str, success: bool, optional: bool = False) -> dict:
    """Return one criterion as the scenario runner writes it (fields of V5)."""
    return {
        "name": name,
        "actor": "vehicle.ika.karl-235",
        "optional": optional,
        "expected": 100000,
        "actual": 294,
        "success": success,
    }


PASSED = [criterion("CollisionTest", True), criterion("RunningRedLightTest", True)]
RUNNER_PASSED = {"scenario": "scenario-generation", "success": True, "criteria": PASSED}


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
        relative = Path(os.path.relpath(output, self.root))
        self.assertTrue(relative.as_posix().startswith("../"))
        self.assertEqual(environment["DATA_DIRECTORY"], relative.as_posix())
        self.assertEqual(environment["BAG_DIRECTORY"], (relative / "bags").as_posix())
        self.assertEqual(environment["OP_DIRECTORY"], (relative / "op").as_posix())
        self.assertTrue((output / "bags").is_dir())
        self.assertTrue((output / "runner").is_dir())
        environment_file = executor.save_environment(environment, {"DATA_DIRECTORY"})
        self.assertEqual(environment_file, relative / "environment.json")
        self.assertTrue((output / "environment.json").is_file())

    def test_output_dir_without_bag(self):
        executor = make_executor("--scenario", "x.xosc", "--output-dir", "out")
        environment = {}
        executor.prepare_output("x", environment)
        self.assertEqual(environment["DATA_DIRECTORY"], "out")
        self.assertEqual(environment["BAG_DIRECTORY"], "")
        self.assertFalse((self.root / "out" / "bags").exists())
        self.assertTrue((self.root / "out" / "runner").is_dir())

    def test_default_run_folder_unchanged(self):
        executor = make_executor("-b")
        environment = {}
        executor.prepare_output("x", environment)
        data_directory = Path(environment["DATA_DIRECTORY"])
        self.assertFalse(data_directory.is_absolute())
        self.assertEqual(data_directory.parent, Path("examples/scenario-execution/scenario-data"))
        self.assertTrue(data_directory.name.startswith("x__"))
        self.assertEqual(environment["BAG_DIRECTORY"], (data_directory / "bags").as_posix())
        self.assertTrue((self.root / data_directory / "bags").is_dir())
        self.assertTrue((self.root / data_directory / "runner").is_dir())


class RunScenarioEnvironmentTest(TempRootTest):
    HOST_VALUES = {"BAG_NAME": "old"}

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

    def test_bag_name_and_relative_directories(self):
        environment = self.run_scenario(
            "-b", "--scenario", "scenarios/x.xosc",
            "--output-dir", "out", "--bag-name", "sim_1",
        )
        self.assertEqual(environment["BAG_NAME"], "sim_1")
        self.assertEqual(environment["DATA_DIRECTORY"], "out")
        self.assertEqual(environment["BAG_DIRECTORY"], "out/bags")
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


class ScenarioRunTest(TempRootTest):
    """Base class: run_scenario once with Docker and the checker replaced."""

    def run_scenario(
        self,
        *argv: str,
        up=0,
        logs=0,
        validate_error=None,
        map_environment=None,
        bag_files=("metadata.yaml", "bag_0.mcap"),
        importer=None,
        runner_payload=RUNNER_PASSED,
    ):
        """Run run_scenario once.

        importer replaces import_scenario when given. runner_payload is written
        as the runner's result file into runner/ (a string as raw text, None
        writes no file). Returns (result.json
        content or None, run folder or None, raised exception or None, whether
        result.json existed during the clean-up); the environment handed to
        docker compose up is kept in self.up_environment.
        """
        scenario = self.scenario()
        executor = make_executor(*argv)
        state = {"folder": None, "result_during_cleanup": None}
        self.up_environment = None

        def fake_map(scenario_file, environment):
            environment.update(map_environment or {"MAP": "campus"})
            return se.MapSelection("map")

        def fake_up(environment, label, compose_log):
            state["folder"] = compose_log.parent
            self.up_environment = dict(environment)
            compose_log.write_text("compose output\n", encoding="utf-8")
            if environment["BAG_DIRECTORY"]:
                name = environment["BAG_NAME"] or "x/rosbag2_test"
                bag = se.ROOT_DIR / environment["BAG_DIRECTORY"] / name
                bag.mkdir(parents=True)
                for file_name in bag_files:
                    (bag / file_name).write_text("x", encoding="utf-8")
            if runner_payload is not None:
                text = (
                    runner_payload
                    if isinstance(runner_payload, str)
                    else json.dumps(runner_payload)
                )
                (compose_log.parent / "runner" / RUNNER_FILE).write_text(
                    text, encoding="utf-8"
                )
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
            mock.patch.object(
                executor,
                "import_scenario",
                side_effect=importer or AssertionError("unexpected import"),
            ),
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


class ResultTest(ScenarioRunTest):
    """result.json for every outcome of run_scenario."""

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
                "error", "runner_exit_code", "started_at",
                "duration_sec", "map", "import", "bag", "files",
            ],
        )
        self.assertEqual(result["format_version"], 1)
        self.assertEqual(result["scenario"], "../scenarios/x.xosc")
        self.assertEqual(result["executed_scenario"], "../scenarios/x.xosc")
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["error"])
        self.assertEqual(result["runner_exit_code"], 0)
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
                f"runner/{RUNNER_FILE}",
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

    def test_output_dir_outside_repository(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        output = Path(outside.name).resolve() / ".sim_run.tmp"
        result, folder, raised, _ = self.run_scenario(
            "-b", "--scenario", "scenarios/x.xosc",
            "--output-dir", str(output), "--bag-name", "sim_1",
        )
        self.assertIsNone(raised)
        self.assertEqual(folder.resolve(), output)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["bag"], "bags/sim_1")
        self.assertTrue((output / "bags" / "sim_1" / "metadata.yaml").is_file())
        self.assertTrue((output / "runner").is_dir())
        self.assertIn("compose.log", result["files"])

    def test_write_error_logged(self):
        (self.root / "out" / "result.json").mkdir(parents=True)
        with self.assertLogs(se.LOGGER, "ERROR") as logs:
            _, _, raised, _ = self.run_scenario(
                "--scenario", "scenarios/x.xosc", "--output-dir", "out"
            )
        self.assertIsNone(raised)
        self.assertIn("Could not write result.json", logs.output[-1])


class CriteriaStatusTest(ScenarioRunTest):
    """Status from the runner's result file when the runner exits with an error."""

    def run_with(self, criteria, up=1, **kwargs):
        """Run once with a runner file that lists criteria; return (result, raised)."""
        payload = {"scenario": "scenario-generation", "success": False, "criteria": criteria}
        result, _, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out",
            up=up, runner_payload=payload, **kwargs,
        )
        return result, raised

    def test_criteria_failed(self):
        result, raised = self.run_with(
            [
                criterion("CollisionTest", True),
                criterion("CheckDrivenDistance", False),
                criterion("RunningRedLightTest", False),
            ]
        )
        self.assertIsInstance(raised, se.subprocess.CalledProcessError)
        self.assertEqual(result["status"], "criteria_failed")
        self.assertEqual(
            result["error"], "Failed criteria: CheckDrivenDistance, RunningRedLightTest"
        )
        self.assertEqual(result["runner_exit_code"], 1)
        self.assertNotIn("criteria", result)
        self.assertIn(f"runner/{RUNNER_FILE}", result["files"])

    def test_only_optional_criterion_failed(self):
        result, _ = self.run_with(
            [criterion("CollisionTest", True), criterion("KeepLane", False, True)]
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], "Scenario runner exited with code 1")

    def test_exit_code_0_is_completed(self):
        result, raised = self.run_with([criterion("CheckDrivenDistance", False)], up=0)
        self.assertIsNone(raised)
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["error"])

    def test_runner_failed_without_result_file(self):
        with self.assertLogs(se.LOGGER, "WARNING") as logs:
            result, _, _, _ = self.run_scenario(
                "--scenario", "scenarios/x.xosc", "--output-dir", "out",
                up=1, runner_payload=None,
            )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], "Scenario runner exited with code 1")
        self.assertIn("found 0", logs.output[0])

    def test_criteria_failed_and_logs_not_collected(self):
        result, _ = self.run_with([criterion("CheckDrivenDistance", False)], logs=3)
        self.assertEqual(result["status"], "criteria_failed")


class FailedCriteriaTest(TempRootTest):
    """failed_criteria on the runner/ folder of a run."""

    def setUp(self):
        super().setUp()
        self.run_folder = self.root / "out"
        (self.run_folder / "runner").mkdir(parents=True)

    def write(self, name: str, payload) -> None:
        """Write payload (JSON, or a string as raw text) into runner/."""
        text = payload if isinstance(payload, str) else json.dumps(payload)
        (self.run_folder / "runner" / name).write_text(text, encoding="utf-8")

    def failed(self):
        """Call failed_criteria and return its result."""
        return make_executor().failed_criteria(self.run_folder, "label")

    def assert_warning(self, message: str) -> None:
        """Check that failed_criteria returns [] and logs message as a warning."""
        with self.assertLogs(se.LOGGER, "WARNING") as logs:
            self.assertEqual(self.failed(), [])
        self.assertIn(message, logs.output[0])

    def test_failed_required_criteria(self):
        self.write(
            RUNNER_FILE,
            {
                "criteria": [
                    criterion("CollisionTest", True),
                    criterion("CheckDrivenDistance", False),
                    criterion("KeepLane", False, True),
                    "x",
                ]
            },
        )
        self.write("notes.txt", "x")
        self.assertEqual(self.failed(), ["CheckDrivenDistance"])

    def test_all_passed(self):
        self.write(RUNNER_FILE, RUNNER_PASSED)
        self.assertEqual(self.failed(), [])

    def test_no_file(self):
        self.assert_warning("found 0")

    def test_missing_runner_folder(self):
        (self.run_folder / "runner").rmdir()
        self.assert_warning("found 0")

    def test_two_files(self):
        self.write("a.json", RUNNER_PASSED)
        self.write("b.json", RUNNER_PASSED)
        self.assert_warning("found 2")

    def test_invalid_json(self):
        self.write(RUNNER_FILE, "{")
        self.assert_warning("Could not read runner result file")

    def test_no_criteria_list(self):
        for payload in ([], {"success": True}, {"criteria": "x"}):
            with self.subTest(payload=payload):
                self.write(RUNNER_FILE, payload)
                self.assert_warning("has no criteria list")


class ImportResultTest(ScenarioRunTest):
    """result.json and the environment with --import (checker replaced)."""

    def importer(self, scenario_file, run_folder, scenario_label):
        """Write an adapted copy like the checker does and return it with its record."""
        folder = run_folder / "scenario" / scenario_file.stem
        folder.mkdir(parents=True)
        imported = folder / scenario_file.name
        imported.write_text("<OpenSCENARIO/>\n", encoding="utf-8")
        (folder / "import.json").write_text("{}\n", encoding="utf-8")
        return imported, {
            "directory": f"scenario/{scenario_file.stem}",
            "actions": ["Renamed ego actor ego_45 to ego_vehicle"],
            "warnings": [],
        }

    def test_import_runs_the_adapted_copy(self):
        result, folder, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out", "--import",
            importer=self.importer,
        )
        self.assertIsNone(raised)
        self.assertEqual(result["scenario"], "../scenarios/x.xosc")
        self.assertEqual(result["executed_scenario"], "scenario/x/x.xosc")
        self.assertEqual(
            result["import"],
            {
                "directory": "scenario/x",
                "actions": ["Renamed ego actor ego_45 to ego_vehicle"],
                "warnings": [],
            },
        )
        self.assertIn("scenario/x/x.xosc", result["files"])
        self.assertEqual(self.up_environment["SCENARIO_FILE"], "run/scenario/x/x.xosc")

    def test_import_into_default_run_folder(self):
        result, folder, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--import", importer=self.importer
        )
        self.assertIsNone(raised)
        self.assertEqual(result["executed_scenario"], "scenario/x/x.xosc")
        self.assertEqual(self.up_environment["SCENARIO_FILE"], "run/scenario/x/x.xosc")

    def test_import_failed(self):
        def failing_importer(scenario_file, run_folder, scenario_label):
            raise se.ScenarioExecutionError("Scenario import failed: no ego")

        result, _, raised, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out", "--import",
            importer=failing_importer,
        )
        self.assertIsInstance(raised, se.ScenarioExecutionError)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], "Scenario import failed: no ego")
        self.assertEqual(result["executed_scenario"], "../scenarios/x.xosc")
        self.assertIsNone(result["import"])
        self.assertIsNone(self.up_environment)

    def test_scenario_inside_scenarios_without_import(self):
        result, _, _, _ = self.run_scenario(
            "--scenario", "scenarios/x.xosc", "--output-dir", "out"
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.up_environment["SCENARIO_FILE"], "scenarios/x.xosc")


class ImportScenarioTest(TempRootTest):
    """import_scenario with the checker call replaced."""

    def setUp(self):
        super().setUp()
        checker = self.root / "checker.py"
        checker.write_text("", encoding="utf-8")
        patcher = mock.patch.object(se, "SCENARIO_CHECKER", checker)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.run_folder = self.root / "out"
        self.run_folder.mkdir()
        self.source = self.scenario("scenario_61a68987_000.xosc")
        self.executor = make_executor("--scenario", "x.xosc", "--import")

    def call(self, returncode=0, payload=None, stdout=None, create=True):
        """Call import_scenario with a replaced checker run.

        Returns (result of import_scenario or raised exception, checker command).
        """
        imported = self.run_folder / "scenario" / "scenario_61a68987_000"
        if create:
            imported.mkdir(parents=True)
            (imported / "scenario_61a68987_000.xosc").write_text("x", encoding="utf-8")
        if payload is None:
            payload = {
                "valid": True,
                "directory": "out/scenario/scenario_61a68987_000",
                "scenario_file": "out/scenario/scenario_61a68987_000/scenario_61a68987_000.xosc",
                "actions": ["Added RosRouteController to ego_vehicle"],
                "warnings": ["No ego AssignRouteAction event found"],
            }
        output = stdout if stdout is not None else json.dumps(payload).encode()
        completed = se.subprocess.CompletedProcess([], returncode, output, b"")
        with mock.patch.object(se, "run_command", return_value=completed) as run:
            try:
                value = self.executor.import_scenario(self.source, self.run_folder, "label")
            except se.ScenarioExecutionError as error:
                value = error
        return value, run.call_args.args[0]

    def test_success(self):
        with self.assertLogs(se.LOGGER, "WARNING") as logs:
            (imported, record), command = self.call()
        self.assertEqual(
            command[2:],
            [
                "import", str(self.source),
                "--output-root", str(self.run_folder / "scenario"),
                "--name", "scenario_61a68987_000",
                "--repo-root", str(self.root),
                "--json",
            ],
        )
        self.assertEqual(
            imported,
            self.run_folder / "scenario/scenario_61a68987_000/scenario_61a68987_000.xosc",
        )
        self.assertEqual(
            record,
            {
                "directory": "scenario/scenario_61a68987_000",
                "actions": ["Added RosRouteController to ego_vehicle"],
                "warnings": ["No ego AssignRouteAction event found"],
            },
        )
        self.assertIn("No ego AssignRouteAction event found", logs.output[0])

    def test_absolute_path_from_checker(self):
        absolute = (
            self.run_folder / "scenario/scenario_61a68987_000/scenario_61a68987_000.xosc"
        )
        payload = {"valid": True, "scenario_file": str(absolute), "warnings": []}
        (imported, _), _ = self.call(payload=payload)
        self.assertEqual(imported, absolute)

    def test_checker_error(self):
        payload = {"valid": False, "errors": ["no ego", "unknown map"], "warnings": []}
        error, _ = self.call(returncode=1, payload=payload, create=False)
        self.assertIsInstance(error, se.ScenarioExecutionError)
        self.assertEqual(str(error), "Scenario import failed: no ego; unknown map")

    def test_invalid_output(self):
        error, _ = self.call(returncode=1, stdout=b"Traceback", create=False)
        self.assertIsInstance(error, se.ScenarioExecutionError)
        self.assertIn("invalid output", str(error))

    def test_no_scenario_file(self):
        error, _ = self.call(payload={"valid": True}, create=False)
        self.assertIsInstance(error, se.ScenarioExecutionError)
        self.assertIn("no imported scenario", str(error))

    def test_imported_file_missing(self):
        payload = {
            "valid": True,
            "scenario_file": "out/scenario/scenario_61a68987_000/scenario_61a68987_000.xosc",
            "warnings": [],
        }
        error, _ = self.call(payload=payload, create=False)
        self.assertIsInstance(error, se.ScenarioExecutionError)
        self.assertIn("imported scenario not found", str(error))


class MountScenarioTest(TempRootTest):
    def setUp(self):
        super().setUp()
        self.run_folder = self.root / "out"

    def file(self, path: Path) -> Path:
        """Create an empty scenario file at path and return it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
        return path

    def test_inside_scenarios(self):
        environment = {}
        make_executor().mount_scenario(
            self.scenario("a/x.xosc"), self.run_folder, environment
        )
        self.assertEqual(environment["SCENARIO_FILE"], "scenarios/a/x.xosc")

    def test_inside_run_folder(self):
        scenario = self.file(self.run_folder / "scenario/x/x.xosc")
        environment = {}
        make_executor().mount_scenario(scenario, self.run_folder, environment)
        self.assertEqual(environment["SCENARIO_FILE"], "run/scenario/x/x.xosc")

    def test_run_folder_outside_repository(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        run_folder = Path(outside.name).resolve() / ".sim_run.tmp"
        scenario = self.file(run_folder / "scenario/x/x.xosc")
        environment = {}
        make_executor().mount_scenario(scenario, run_folder, environment)
        self.assertEqual(environment["SCENARIO_FILE"], "run/scenario/x/x.xosc")

    def test_outside_scenarios_needs_import(self):
        scenario = self.file(self.root / "elsewhere" / "x.xosc")
        with self.assertRaisesRegex(se.ScenarioExecutionError, "need --import"):
            make_executor().mount_scenario(scenario, self.run_folder, {})

    def test_run_folder_only_prebuilt_maps(self):
        scenario = self.file(self.run_folder / "scenario/x/x.xosc")
        for name in ("CUSTOM_OPENDRIVE", "CUSTOM_LANELET"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                    se.ScenarioExecutionError, "only prebuilt CARLA maps"
                ):
                    make_executor().mount_scenario(
                        scenario, self.run_folder, {name: "map"}
                    )


class ImportOptionTest(unittest.TestCase):
    def test_default(self):
        self.assertFalse(parse("-c", "config.json").import_scenario)

    def test_import(self):
        self.assertTrue(parse("-c", "config.json", "--import").import_scenario)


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
