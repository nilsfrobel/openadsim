# Example: *Scenario Execution*

Scenario execution allows the behavior of a system under test, such as OpenADStack, to be assessed within a defined traffic situation. It enables reproducible functional tests, safety analyses, and regression testing.

OpenADSim separates the simulated environment (background traffic and weather) from scenario execution through two independent profile groups:

| Group | Compose profiles | Use case |
| --- | --- | --- |
| Environment | `no-environment`, `environment` | Disable or generate random background traffic and weather |
| Execution | `no-testing`, `manual-testing`, `automated-testing` | Select scenarios in RViz or run a configured scenario automatically |

The CARLA default is `environment` together with `manual-testing`. The scenario-execution example uses `no-environment` together with `automated-testing` so unrelated random actors and changing weather do not affect reproducible runs.

In the Configuration GUI, background traffic (`TRAFFIC`) and weather (`WEATHER`) are part of the scenario settings, and the environment profile follows them. A scenario takes precedence where it defines the environment itself: an OpenSCENARIO `EnvironmentAction` sets the weather when the scenario starts, and the weather cycle (`WEATHER=Cycle`) then pauses. A scenario without an `EnvironmentAction` keeps the weather of `WEATHER`. Background traffic drives alongside the scenario's actors.

> [!IMPORTANT]
> Scenario execution using OpenSCENARIO is currently supported only with CARLA. Make sure that the [OpenADS system requirements](https://openads-project.github.io/start/start.html#requirements) are met before starting.

## How It Works

An [ASAM OpenSCENARIO](https://www.asam.net/standards/detail/openscenario-xml/) (`.xosc`) file references a map and defines participants, actions, triggers, and test end conditions. The [CARLA scenario runner](https://github.com/openads-project/carla-scenario-runner) coordinates the scenario actors while [OpenADStack](https://github.com/openads-project/openadstack) controls the `ego_vehicle` in closed loop.

The supplied scenarios assign the [`ros_vehicle_control_route_action.py`](https://github.com/openads-project/carla-scenario-runner/blob/main/srunner/scenariomanager/actorcontrols/ros_vehicle_control_route_action.py) controller to the ego vehicle. This controller forwards the route defined in OpenSCENARIO to OpenADStack and sets the initial position and speed.

OpenSCENARIO does not define test criteria, but the CARLA scenario runner evaluates `StopTrigger` conditions with predefined names, such as collision, wrong-lane, red-light, or driven-distance criteria, and prints the result through the scenario runner.

## Demo Scenarios

Demo scenarios are stored in [`scenarios`](https://github.com/openads-project/openadsim/tree/main/scenarios). Four use `campus`, one uses `aldenhoven`, and one uses a synthetic OpenDRIVE map. `campus` and `aldenhoven` are two of the prebuilt CARLA maps included with OpenADSim.

| Scenario | Map | Content | Source |
| --- | --- | --- | --- |
| `campus_following.xosc` | `campus` | Following a vehicle on a straight route | `scenario.generator` (will be released soon) |
| `campus_intersecting_with_vehicle_from_left.xosc` | `campus` | Interaction with a vehicle approaching from the left | `scenario.generator` (will be released soon) |
| `campus_merging_following_with_cyclist_from_right.xosc` | `campus` | Merging and following a cyclist approaching from the right | `scenario.generator` (will be released soon) |
| `campus_turning_left.xosc` | `campus` | Ego left-turn route | [simple-scenario](https://github.com/ika-rwth-aachen/simple-scenario) |
| `atc_turn_left_intersecting_vehicle_from_left_turning_left.xosc` | `aldenhoven` | Left turn with an intersecting vehicle from the left | [simple-scenario](https://github.com/ika-rwth-aachen/simple-scenario) |
| `synthetic_curve_cut_in.xosc` | Custom `synthetic_curve_cut_in.xodr` | Vehicle cut-in on a curved road | [simple-scenario](https://github.com/ika-rwth-aachen/simple-scenario) |

The scenarios can be used as templates or replaced with compatible OpenSCENARIO files. Authoring tools such as [simple-scenario](https://github.com/ika-rwth-aachen/simple-scenario) and `scenario.generator` (will be released soon) support the creation of individual concrete scenarios. Real-world scenarios can also be explored using [scenario.center](https://scenario.center).

> [!NOTE]
> **Extending the workflow with [scenario.center](https://scenario.center/)**
>
> While the scenario generation tools above focus on individual scenarios, scenario.center covers the preceding steps of a scenario-based evaluation workflow. It derives scenario concepts from real-world traffic observations and supports scenario identification, analysis, comparison, and structured storage in a searchable database. Coverage, occurrence likelihood, and risk information help select relevant cases and build representative test catalogs. Compatible concrete OpenSCENARIO and OpenDRIVE files can then be incorporated into OpenADSim workflows.

## Import and Validate Custom Scenarios

Use **Import scenario** in the Configuration GUI to upload an `.xosc` file, plus `.xodr` and Lanelet2 `.osm` files for custom maps. **Validate and import** checks compatibility, adapts a copy for OpenADSim, and selects the imported scenario and map. In addition, all scenarios are also checked automatically before execution. For CLI usage and details, see the [scenario-checker documentation](https://github.com/openads-project/openadsim/blob/main/utils/scenario-checker/README.md).

## Manual Scenario Execution Using RViz

Manual mode lets you select, start, and repeat scenarios through RViz. OpenADStack controls the `ego_vehicle`, while the CARLA scenario runner controls the other scenario participants.

> [!IMPORTANT]
> Before starting a scenario in RViz, make sure the ego vehicle is stationary and no route is active. Ensure that OpenADStack has control and  manual control is deactivated.

1. Configure and start OpenADSim from the repository root:

   ```bash
   COMPOSE_PROFILES=carla,no-environment,manual-testing,no-perception,planning \
   docker compose up -d
   ```

   The same profiles can alternatively be selected in the Configuration GUI.

2. In the RViz `CarlaControl` panel, choose a scenario from the drop-down list and execute it. The list only contains scenarios that match the active map. Inspect the execution in RViz and CARLA; scenarios can be selected and re-executed without restarting the complete setup.

   ![Scenario selection in the RViz CarlaControl panel](./assets/scenario-selection.png)

3. Stop the simulation when finished:

   ```bash
   docker compose down
   ```

## Automated Scenario Execution

### Run One Scenario Automatically

The `automated-testing` profile starts `SCENARIO_FILE` immediately and reports the scenario-runner result to the console. The selected map must match `RoadNetwork/LogicFile` in the scenario.

1. Configure and start OpenADSim from the repository root:

   ```bash
   COMPOSE_PROFILES=carla,no-environment,automated-testing,no-perception,planning \
   SCENARIO_FILE=scenarios/scenario-generator/campus_following.xosc \
   MAP=campus \
   docker compose up -d
   ```

2. Follow the scenario-runner output until the test has finished:

   ```bash
   docker compose logs --follow carla-scenario-runner-ros-automated-testing
   ```

3. Stop the simulation:

   ```bash
   docker compose down
   ```

### Execute Multiple Scenarios

[`scenario-execution.py`](../examples/scenario-execution/scenario-execution.py) runs a set of `.xosc` files sequentially and restarts all Compose services between scenarios. This isolates every run and allows maps, vehicles, and sensors to vary within one testing campaign.

```bash
./examples/scenario-execution/scenario-execution.py \
  -c examples/scenario-execution/example.json
```

The required `-c <FILE>` provides the complete simulation environment and the repository `.env` is not loaded. Use [`example.json`](../examples/scenario-execution/example.json) as a template. Its top-level `env` applies globally, while ordered `scenario` or `match` rules override individual values. Every effective `COMPOSE_PROFILES` value must contain `carla` and `automated-testing` and must not contain `sumo` or `manual-testing`.

The table below describes all other options available in addition to `-c`.

| Option | Effect |
| --- | --- |
| `-c <FILE>` | JSON config with the complete simulation environment (required) |
| `-d <FOLDER>` | Folder searched for scenarios (default: `scenarios`) |
| `-f <PATTERN>` | File name filter for the scenarios (default: `*.xosc`) |
| `-b` | Records a ROS bag for each scenario |
| `-o` | Records a ROS bag and converts it to Omega-Prime (needs `OP_OPENDRIVE` for prebuilt CARLA maps) |
| `-t <SEC>` | Delay between two scenarios in seconds (default: `5`) |
| `-p` | Pulls the Compose images before running |
| `-h` | Shows all options and the details of the config |

> [!NOTE]
> Run `./examples/scenario-execution/scenario-execution.py -h` for all available options.

For traceability, every scenario execution gets its own run folder with the results and the effective environment:

```text
examples/scenario-execution/scenario-data/<scenario-name>__<YYYYMMDDTHHMMSSZ>/
├── result.json       # machine-readable result of the run
├── environment.json  # effective JSON and runner-derived environment
├── compose.log       # complete Docker Compose output
├── scenario.log      # scenario-runner output and evaluation
├── runner/           # result file of the scenario runner (JSON, all criteria), empty if the scenario has no criteria
├── bags/             # ROS bags, when a bag-recorder service is enabled
└── op/               # Omega-Prime output created with -o
```

The [Omega-Prime](https://github.com/ika-rwth-aachen/omega-prime) output generated by the automated scenario execution described above allows recorded runs to be validated, visualized, compared, and evaluated using interaction metrics such as PET, TTC, and THW. Omega-Prime represents dynamic objects, maps, and environmental data in a common format based on the [Open Simulation Interface](https://www.asam.net/standards/detail/osi/) and also serves as a data-compatibility layer in [scenario.center](https://scenario.center/).

### Run Scenarios from Another Tool

Other tools can run exactly one scenario into a folder of their choice and read the outcome from `result.json`:

```bash
./examples/scenario-execution/scenario-execution.py \
  -c examples/scenario-execution/example.json -b --import \
  --scenario scenarios/scenario-generator/campus_following.xosc \
  --output-dir ../runs/campus_following \
  --bag-name campus_following_001 \
  --project-name scenario-run
```

| Option | Effect |
| --- | --- |
| `--scenario <FILE>` | Runs only this OpenSCENARIO file instead of searching a folder. It cannot be combined with the folder search options `-d` and `-f`. |
| `--output-dir <DIR>` | Uses `<DIR>` as the run folder instead of `scenario-data/<scenario-name>__<timestamp>`. A relative `<DIR>` is resolved against the repository root, here `<parent folder>/runs/campus_following`. `<DIR>` must not exist or must be empty. Only with `--scenario`. All containers of the run and the bag belong to the user of the script, unless `DOCKER_UID`/`DOCKER_GID` are already set. |
| `--import` | Imports the scenario with the [scenario checker](https://github.com/openads-project/openadsim/blob/main/utils/scenario-checker/README.md) into `<run folder>/scenario/<name>/` and runs the adapted copy, in the same way as **Import scenario** in the Configuration GUI. Required for a scenario outside the `scenarios` folder. |
| `--bag-name <NAME>` | Writes the bag to `bags/<NAME>/` instead of `bags/<scenario-name>/rosbag2_<date>/`. A bag is only recorded with `-b` or `-o`, so `--bag-name` requires one of them. |
| `--project-name <NAME>` | Passes Docker Compose's `-p <NAME>` to every `docker compose` call, so two runs on one machine do not touch each other's containers. |

The run folder contains the files listed in the folder structure example in [Execute Multiple Scenarios](#execute-multiple-scenarios), plus `scenario/<name>/` with the adapted copy and the import report when `--import` is used. Paths in `result.json` are relative to the run folder:

```json
{
  "format_version": 1,
  "scenario": "../../openadsim/scenarios/scenario-generator/campus_following.xosc",
  "executed_scenario": "scenario/campus_following/campus_following.xosc",
  "status": "completed",
  "error": null,
  "runner_exit_code": 0,
  "started_at": "2026-12-15T13:10:21+00:00",
  "duration_sec": 232.784,
  "map": "campus",
  "import": {
    "directory": "scenario/campus_following",
    "actions": [
      "Normalized actor type properties",
      "Replaced 1 ego ControllerAction element(s) with RosRouteController",
      "Raised 2 initial teleport position(s) by 0.1 m",
      "Added 6 ScenarioRunner criterion/criteria"
    ],
    "warnings": [
      "No ego AssignRouteAction event found; route-completion StopTrigger was not added"
    ]
  },
  "bag": "bags/campus_following_001",
  "files": ["bags/campus_following_001/metadata.yaml", "compose.log", "environment.json", "..."]
}
```

| Field | Content |
| --- | --- |
| `format_version` | Increased with every change that breaks readers |
| `scenario`, `executed_scenario` | Given scenario and the file actually run (the adapted copy with `--import`) |
| `status` | `completed`, `criteria_failed`, `error` or `interrupted` (see below) |
| `error` | Reason when the status is not `completed`, otherwise `null` |
| `runner_exit_code` | Exit code of the scenario runner, `null` if it did not run to the end |
| `started_at`, `duration_sec` | Start time (UTC) and duration of the run |
| `map` | Prebuilt CARLA map, or the custom OpenDRIVE file |
| `import` | Folder, changes and warnings of the import, `null` without `--import` |
| `bag` | Folder of the complete bag (with `metadata.yaml`), `null` without a complete bag |
| `files` | All files of the run folder except `result.json` |

| Status | Meaning |
| --- | --- |
| `completed` | The scenario runner finished with exit code 0. |
| `criteria_failed` | The scenario ran to the end, but a required criterion failed. `error` names the failed criteria; all criteria with expected and actual values are in the runner's file in `runner/`. |
| `error` | The run failed, for example during the import, the validation or in the scenario runner. |
| `interrupted` | The run was stopped with Ctrl+C. The bag recorder finishes its bag before the containers stop. |

`result.json` is missing only when the call fails before the run folder is created, for example with invalid options or an output folder that is not empty.

When the script runs in a container, the OpenADSim folder, the scenario and the output folder must be mounted under the same path as on the host, and the container needs the Docker socket and a Docker Compose plugin that supports volumes of type `image`.

> [!NOTE]
> Imported scenarios currently support only prebuilt CARLA maps, not a custom OpenDRIVE or Lanelet2 map.

## Scaling with OpenADScale

OpenADScale enables scalable, scenario-based testing of large scenario catalogs on multi-node Kubernetes clusters, as described in [*Scalable Distributed Simulation-Based Testing for Automated Driving Systems*](https://arxiv.org/abs/2608.20904). Simulation runs can be distributed across multiple machines and executed in parallel, moving beyond the local, sequential Docker Compose workflow.

> [!NOTE]
> OpenADScale is not yet publicly available. If you are interested, please contact us through [OpenADS support](https://openads-project.github.io/support/support.html).

To create these distributed simulation environments, OpenADScale uses the published OpenADService [Helm Charts](https://helm.sh/docs/topics/charts/) to deploy all services required for a simulation. [Helmfile](https://helmfile.readthedocs.io/en/stable/) combines the individual charts and their configuration into a complete, reproducible OpenADSim deployment. This makes it possible to define service versions, simulation settings, and Kubernetes resources consistently for an entire execution campaign.

[Argo Workflows](https://argoproj.github.io/workflows/) then orchestrates the campaign lifecycle on Kubernetes: it provisions an isolated simulation environment for each scenario, starts and monitors the run, collects logs and results, and releases the resources after completion.
