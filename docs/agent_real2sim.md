# Data Center LAB — Agentic Real-to-Sim Digital Twin

**Project Planning & Implementation Roadmap**

**Version:** 1.0  
**Project Type:** Agentic Real-to-Sim / Digital Twin  
**Target Environment:** Physical Data Center Laboratory  
**Frontend:** HTML + CSS + JavaScript + Three.js  
**3D Modeling:** Blender + Blender Python API  
**AI Agent:** GPT-6 Astra  
**Backend:** Python (FastAPI)  
**Model Format:** GLB / glTF

---

# 1. Project Overview

## 1.1 Project Background

This project aims to construct a three-dimensional digital twin of a real data center laboratory.

The physical environment consists of a glass-enclosed room, server rack, server, air-conditioning equipment, environmental sensors, power measurement devices, and a photovoltaic energy system.

The initial objective is to reconstruct the physical laboratory in Blender using real-world photographs, measured dimensions, and equipment specifications. The resulting 3D model will be exported in GLB format and integrated into an existing HTML-based monitoring platform using Three.js.

The digital twin will subsequently be extended with real-time sensor data, spatial temperature-field reconstruction, and physics-based simulation.

An AI agent will assist in scene understanding, 3D model generation, validation, and iterative refinement.

## 1.2 Overall Objectives

The project has five major objectives:

1. **Real-to-3D Reconstruction:** Reconstruct the real laboratory environment as a geometrically consistent 3D scene.
2. **Agentic Scene Construction:** Use GPT-6 Astra and Blender Python API to automate and iteratively refine scene construction.
3. **Web-based Digital Twin:** Integrate the reconstructed environment into the existing HTML frontend using Three.js.
4. **Measurement Integration:** Map real sensors and measurement devices to their corresponding 3D positions and display real-time data.
5. **Physics-aware Digital Twin:** Gradually introduce spatial temperature reconstruction, thermal dynamic models, and future simulation-based control.

## 1.3 Development Principles

The project follows an incremental development strategy.

- Build the basic 3D environment before implementing physical simulation.
- Use real measurements whenever available.
- Keep unknown dimensions and equipment positions configurable.
- Separate geometry, sensor information, real-time data, and physical models.
- Maintain a consistent coordinate system across Blender, Python, and Three.js.
- Ensure that future modules can be added without redesigning the entire system.

---

# 2. Overall Technical Architecture

The proposed architecture consists of five layers.

## Layer 1: Physical Environment

The actual laboratory and its equipment.

Main components:

- Glass-enclosed laboratory room.
- Glass doors and metal frames.
- Server rack and server.
- Air-conditioning equipment.
- Temperature and humidity sensors.
- Air velocity sensors.
- Power meters.
- CO₂ sensors.
- Photovoltaic panel and battery system.

## Layer 2: Agentic Scene Construction

GPT-6 Astra assists in converting physical-world information into a structured 3D scene.

Main tasks:

- Analyze photographs and equipment references.
- Interpret room dimensions and spatial relationships.
- Generate Blender Python scripts.
- Construct and modify 3D objects.
- Inspect rendered results.
- Identify geometric and structural errors.
- Refine the scene iteratively.

## Layer 3: 3D Digital Twin

Blender provides the modeling environment, while Three.js provides browser-based visualization.

Main components:

- Blender scene and object hierarchy.
- Geometry and material management.
- GLB export.
- Three.js model loading.
- Interactive camera controls.
- Device selection and information panels.

## Layer 4: Data Integration

Python provides data collection and processing services.

Main components:

- Modbus RTU data collection.
- Sensor registry.
- Real-time data processing.
- WebSocket communication.
- Spatial sensor mapping.
- Temperature-field computation.

## Layer 5: Physics and Control

This layer will be developed in later stages.

Potential components:

- Spatial temperature reconstruction.
- RC thermal dynamic models.
- CFD simulation.
- Model calibration.
- MPC.
- Model-based reinforcement learning.
- Real equipment control.

---

# 3. Development Roadmap

The project is divided into five major development phases.

## Phase I — Basic 3D Environment Reconstruction

**Objective:** Construct the main physical laboratory environment in Blender and display it in a web browser.

This is the first development priority.

### Task 1.1: Collect Real-world Information

Collect the following information:

**Room geometry**
- Room length.
- Room width.
- Room height.
- Glass wall dimensions.
- Glass door dimensions.
- Metal frame dimensions.
- Floor and ceiling structure.

**Equipment geometry**
- Server rack dimensions.
- Server dimensions.
- Air-conditioner dimensions.
- Equipment positions and orientations.

**Reference photographs**
- Front view of the laboratory.
- Rear view.
- Left-side view.
- Right-side view.
- Server rack front and rear views.
- Air-conditioner details.

Room dimensions and equipment positions that have not yet been measured must remain configurable parameters or provisional placeholders. They must not be treated as verified physical dimensions.

### Task 1.2: Establish the Coordinate System

Use a unified engineering coordinate system:

- X-axis: Left-to-right direction.
- Y-axis: Entrance-to-interior direction.
- Z-axis: Vertical direction.

Use meters as the engineering unit.

All equipment and sensor positions will be represented using this coordinate system.

Blender uses Z-up coordinates. Three.js integration must account for the glTF coordinate convention and ensure consistent coordinate transformations.

### Task 1.3: Build the Main Scene in Blender

Create the following object hierarchy:

```text
DataCenterLab
│
├── Building
│   ├── Floor
│   ├── Glass_Wall_Left
│   ├── Glass_Wall_Right
│   ├── Glass_Wall_Back
│   ├── Glass_Door
│   ├── Metal_Frame
│   └── Ceiling
│
├── Equipment
│   ├── Rack_01
│   │   └── Server_01
│   │
│   └── Air_Conditioner_01
│
├── Sensor_Anchors
│   ├── Temperature_Anchors
│   ├── Humidity_Anchors
│   ├── WindSpeed_Anchors
│   ├── Power_Anchors
│   └── CO2_Anchors
│
└── Energy_System_Anchors
    ├── PV_Panel_Anchor
    ├── Battery_Anchor
    └── Illuminance_Anchor
```

The initial version only needs the building and major equipment geometry.

Sensor and energy-system anchors can remain empty or provisional.

The photovoltaic panel and battery positions will be finalized after physical installation measurements become available.

### Task 1.4: Automate Modeling Using Blender Python API

Use Blender's `bpy` API to generate scene objects programmatically.

Suggested scripts:

```text
blender/scripts/
├── create_room.py
├── create_glass.py
├── create_door.py
├── create_rack.py
├── create_server.py
├── create_air_conditioner.py
└── export_glb.py
```

Model dimensions and positions should be read from external JSON configuration files rather than hardcoded throughout the scripts.

### Task 1.5: GPT-6 Astra-assisted Modeling

Establish an iterative modeling workflow:

1. Provide photographs and measurement information to the agent.
2. Ask the agent to analyze the physical scene.
3. Generate Blender Python scripts.
4. Execute scripts in Blender.
5. Render multiple views.
6. Return rendered images to the agent.
7. Compare the generated model with the real photographs.
8. Modify geometry and object positions.
9. Save the updated Blender project.

The agent should assist with code generation, scene inspection, and refinement.

Script execution should take place in a controlled local environment.

### Phase I Deliverables

- Editable Blender project (`.blend`).
- Blender Python modeling scripts.
- Structured scene hierarchy.
- Initial GLB model.
- Multi-view rendering results.

**Acceptance criteria:**

The main room structure and major equipment are represented in 3D with configurable dimensions and positions.

---

## Phase II — Three.js Web Integration

**Objective:** Display the reconstructed 3D laboratory in the existing HTML frontend.

### Task 2.1: Export GLB

Export the final Blender scene as:

```text
data_center_lab.glb
```

The GLB should contain:

- Geometry.
- Materials.
- Textures.
- Object hierarchy.
- Relevant static object metadata.

Real-time sensor values should not be stored in the GLB.

### Task 2.2: Integrate Three.js

Use:

- Three.js.
- GLTFLoader.
- OrbitControls.

The frontend should support:

- Left mouse button: Rotate.
- Right mouse button: Pan.
- Mouse wheel: Zoom.
- Object selection.
- Camera positioning.
- Object visibility control.

### Task 2.3: Develop the 3D Viewer

Suggested frontend modules:

```text
frontend/
│
├── index.html
│
├── css/
│   └── digital-twin.css
│
├── js/
│   ├── main.js
│   ├── scene.js
│   ├── model-loader.js
│   ├── controls.js
│   ├── device-manager.js
│   └── sensor-manager.js
│
└── models/
    └── data_center_lab.glb
```

### Task 2.4: Integrate with Existing Dashboard

The existing monitoring dashboard should remain available.

The 3D viewer can be introduced as a separate page or functional module.

Suggested navigation:

```text
Data Center LAB
│
├── Real-time Monitoring
│
├── 3D Digital Twin
│
├── Environmental Monitoring
│
├── Temperature Field
│
└── Data & Analysis
```

### Phase II Deliverables

- Working HTML-based 3D viewer.
- GLB loading functionality.
- Interactive camera controls.
- Basic object selection.
- Integration with the existing dashboard.

**Acceptance criteria:**

The laboratory can be freely rotated, translated, and zoomed in the browser.

---

## Phase III — Equipment and Sensor Mapping

**Objective:** Map real physical devices to corresponding objects and positions in the 3D scene.

### Task 3.1: Establish Device Registry

Each physical device should have a unique identifier.

Examples:

```text
RACK_01
SERVER_01
AC_01

TH01
TH02

PT100_01
PT100_02

WIND_01
POWER_01
CO2_01
```

Each device should contain:

- Device ID.
- Device type.
- Physical location.
- 3D coordinates.
- Measurement unit.
- Communication protocol.
- Modbus address or channel, where applicable.
- Associated 3D object or spatial region.

### Task 3.2: Create Sensor Anchors

Sensor positions will be represented as independent 3D objects.

Suggested hierarchy:

```text
Sensor_Anchors
│
├── Room_Sensors
│   ├── TH01
│   ├── TH02
│   └── CO2_ROOM
│
├── Rack_Sensors
│   ├── RACK_IN_TEMP
│   ├── RACK_OUT_TEMP
│   ├── RACK_IN_WIND
│   └── RACK_OUT_WIND
│
├── AC_Sensors
│   ├── AC_IN_TEMP
│   ├── AC_OUT_TEMP
│   └── AC_POWER
│
└── Energy_Sensors
    ├── PV_ILLUMINANCE
    └── BATTERY_POWER
```

The initial positions can be provisional and updated when the physical installation is finalized.

### Task 3.3: Connect Real Sensor Data

Use Python to collect data from physical devices.

Proposed architecture:

```text
Physical Sensors
      |
      v
Modbus Collector
      |
      v
Python Backend
      |
      +------> Dashboard
      |
      +------> 3D Sensor Markers
      |
      +------> Data Storage
```

Use WebSocket to deliver real-time updates to the frontend.

### Task 3.4: Display Real-time Measurements

When selecting a sensor or device, display:

- Device name.
- Current measurement.
- Unit.
- Timestamp.
- Historical data.
- Communication status.

### Phase III Deliverables

- Device registry.
- Sensor coordinate mapping.
- Modbus data collection.
- WebSocket communication.
- Interactive 3D sensor markers.

**Acceptance criteria:**

Actual sensor measurements are correctly associated with their corresponding 3D positions and displayed in the browser.

---

## Phase IV — Spatial Temperature Field Reconstruction

**Objective:** Reconstruct and visualize the three-dimensional temperature distribution of the laboratory.

This phase begins after sufficient real temperature measurements become available.

### Task 4.1: Define Temperature Domains

Establish three separate temperature domains:

1. Room Air Temperature Field.
2. Rack Air Temperature Field.
3. Surface Temperature Field.

Surface temperature measurements should not be directly mixed with air temperature measurements.

### Task 4.2: Establish Spatial Grids

Use a nonuniform three-dimensional grid.

Suggested initial computational resolutions:

- Room: 10 cm.
- Rack: 2.5–5 cm.
- Surface: 5–10 cm.

These are computational grid resolutions, not guaranteed measurement resolutions.

### Task 4.3: Implement Reconstruction Algorithms

Start with:

- Inverse Distance Weighting (IDW).
- Domain-aware anisotropic IDW.

Then evaluate:

- Radial Basis Function (RBF).
- Kriging.

Use cross-validation to compare reconstruction accuracy.

### Task 4.4: Implement Three.js Visualization

Develop three visualization modes:

1. Horizontal temperature slices.
2. Three-dimensional volumetric temperature rendering.
3. Three-dimensional isosurfaces.

Also visualize uncertainty and valid spatial coverage.

### Phase IV Deliverables

- Spatial temperature-field service.
- Three-dimensional room grid.
- Rack-local temperature grid.
- Temperature visualization.
- Reconstruction accuracy evaluation.

**Acceptance criteria:**

The browser can display spatial temperature distributions calculated from real sensor measurements.

---

## Phase V — Physics-based Simulation and Real2Sim2Real

**Objective:** Extend the digital twin into a physics-aware simulation and control platform.

Potential developments:

- RC thermal dynamic modeling.
- Airflow and thermal coupling.
- CFD integration.
- Model parameter identification.
- Simulation calibration using real measurements.
- MPC.
- Model-based reinforcement learning.
- Real equipment control.

The long-term objective is to establish a Real2Sim2Real loop:

```text
Real Data Center
      |
      v
Agentic Real-to-Sim
      |
      v
Digital Twin
      |
      v
Physics-based Simulation
      |
      v
MPC / RL Controller
      |
      v
Sim-to-Real
      |
      v
Real Equipment
      |
      v
Measurement Feedback
      |
      +------> Model Calibration
```

Real equipment deployment must include safety constraints, manual override, and validation before closed-loop operation.

---

# 4. Project Directory Structure

The proposed project structure is:

```text
data-center-digital-twin/
│
├── assets/
│   ├── photos/
│   │   └── real_room/
│   │
│   ├── references/
│   │   ├── equipment_list.xlsx
│   │   ├── room_measurements.xlsx
│   │   └── sensor_layout.xlsx
│   │
│   └── models/
│       ├── server/
│       ├── air_conditioner/
│       ├── photovoltaic/
│       └── battery/
│
├── blender/
│   ├── scenes/
│   │   └── data_center_lab.blend
│   │
│   ├── scripts/
│   │   ├── create_room.py
│   │   ├── create_glass.py
│   │   ├── create_door.py
│   │   ├── create_equipment.py
│   │   └── export_glb.py
│   │
│   └── config/
│       ├── room.json
│       ├── equipment.json
│       └── sensors.json
│
├── frontend/
│   ├── index.html
│   ├── css/
│   ├── js/
│   └── models/
│
├── backend/
│   ├── main.py
│   ├── devices/
│   ├── services/
│   ├── algorithms/
│   └── schemas/
│
├── data/
│   ├── raw/
│   ├── processed/
│   └── field_cache/
│
├── docs/
│   ├── PROJECT_PLAN.md
│   ├── coordinate_system.md
│   ├── model_structure.md
│   ├── sensor_mapping.md
│   └── development_log.md
│
└── README.md
```

During Phase I, only the Blender and frontend modules need to be implemented.

Other directories can be reserved for future development.

---

# 5. AI Agent and Blender Execution Workflow

GPT-6 Astra will serve as an AI-assisted scene construction agent.

The initial workflow is:

```text
Real-world Photos and Measurements
              |
              v
       GPT-6 Astra
              |
              v
     Scene Understanding
              |
              v
  Blender Python Script Generation
              |
              v
       Blender Execution
              |
              v
       Scene Rendering
              |
              v
       Visual Evaluation
              |
              v
       Scene Refinement
              |
              v
          GLB Export
```

The agent should be able to:

- Read structured room and equipment configurations.
- Generate and modify Blender Python scripts.
- Create and organize scene objects.
- Inspect rendered images.
- Identify missing or incorrectly positioned objects.
- Revise the scene based on measured constraints.

The initial implementation can use manually triggered script execution.

More autonomous tool execution can be introduced later.

---

# 6. Important Design Decisions

The following principles should be maintained throughout development.

## 6.1 Separate Geometry and Real-time Data

GLB stores static geometry, materials, and object metadata.

Real-time sensor values should be obtained from the Python backend.

## 6.2 Use Stable Object Identifiers

Each physical device and 3D object should have a stable ID.

For example:

```text
SERVER_01
RACK_01
AC_01
PT100_RACK_IN
```

This allows the 3D model and backend to communicate without relying on object display names.

## 6.3 Maintain a Unified Coordinate System

All room, equipment, and sensor coordinates must use the same engineering coordinate system.

Coordinate transformations should be handled explicitly when exporting and loading GLB.

## 6.4 Keep Unknown Parameters Configurable

Unknown dimensions and positions should be represented by configurable parameters.

Do not fabricate measurements or treat estimated dimensions as verified physical information.

## 6.5 Preserve Future Extensibility

The initial geometry and frontend architecture should allow additional devices, sensors, data layers, and simulation modules without rebuilding the entire project.

---

# 7. Current Development Status

At project initialization:

| Item | Status |
|---|---|
| Existing HTML monitoring dashboard | Available |
| Real laboratory photographs | Available |
| Equipment inventory | Available |
| Room length | Not measured |
| Room width | Not measured |
| Room height | Not measured |
| Glass door dimensions | Not measured |
| Server rack dimensions | Not measured |
| Equipment spatial coordinates | Partially known |
| Sensor installation positions | Not finalized |
| Photovoltaic installation position | Not finalized |
| Real-time sensor data integration | Future phase |
| Temperature-field reconstruction | Future phase |
| Physics-based simulation | Future phase |

The first development milestone is therefore the construction of a configurable 3D room model.

---

# 8. Immediate Action Plan

The next actions should be performed in the following order.

### Step 1 — Prepare the Project Environment

- Create the project directory.
- Organize existing laboratory photographs.
- Save the equipment inventory.
- Establish the Blender and Python execution environment.

### Step 2 — Establish the Basic Room Geometry

- Define a configurable room dimension file.
- Create the floor and glass walls.
- Create the glass door and metal frames.
- Establish the coordinate system.

If measurements are not available, use provisional dimensions only for visual blockout and clearly label them as unverified.

### Step 3 — Add Major Equipment

- Create the server rack.
- Add one server.
- Add the air conditioner.
- Adjust equipment positions based on photographs and available measurements.

### Step 4 — Render and Validate

- Generate front, rear, left, right, and perspective views.
- Compare the generated model with real photographs.
- Correct structural and geometric errors.

### Step 5 — Export GLB

- Export the Blender scene.
- Verify object hierarchy and materials.
- Check coordinate orientation and model scale.

### Step 6 — Integrate into HTML

- Load GLB using Three.js.
- Implement OrbitControls.
- Add object selection.
- Integrate the 3D viewer into the existing dashboard.

### First Milestone

**A configurable, realistic, interactive 3D reconstruction of the actual Data Center LAB, accessible through the existing web platform.**

No real-time sensor data, temperature-field reconstruction, CFD, or closed-loop control is required for this milestone.

---

# 9. Long-term Research Direction

The engineering project also provides a foundation for research on Agentic Real-to-Sim.

A potential research direction is:

**Agentic Real-to-Sim for Measurement-Ready Digital Twin Construction in Data Centers**

Potential research questions:

- How can multimodal agents autonomously reconstruct structured physical environments?
- How can real-world equipment and measurement devices be mapped into a consistent 3D scene?
- How can visual feedback and geometric constraints improve scene reconstruction?
- How can an agent autonomously validate and refine the resulting digital twin?
- Can the generated environment directly support downstream physical modeling and simulation?

The subsequent research direction is Agentic Real2Sim2Real, integrating real-world measurements, physics-based simulation, model calibration, and safe equipment control.

The first priority, however, is to build a reliable and measurable Real-to-Sim pipeline.

**Project philosophy: Build the physical scene first, connect real measurements second, reconstruct physical fields third, and implement simulation-based control last.**