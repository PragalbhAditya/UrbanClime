# MASTER DEVELOPMENT PROMPT — URBANCLIME
## Build a Complete Urban Climate Intelligence, 3D Building Design & Simulation Platform

Act as a **Principal Software Architect, Senior Full-Stack Engineer, GIS Specialist, Computational Geometry Engineer, Building Physics Engineer, Climate Scientist, 3D Graphics Developer, IoT Engineer and Product Designer**.

Your task is to architect, develop, test and deploy a production-oriented application named **UrbanClime**.

Do not build a simple dashboard, static website or superficial hackathon prototype. Build a sophisticated, modular, extensible climate intelligence platform that combines GIS, 3D architectural design, building simulation, daylight modelling, urban microclimate analysis, satellite data, IoT monitoring and AI-assisted design optimization.

The objective is to let architects, real-estate developers, engineers, educational institutions, industrial facilities, municipalities and urban planners understand and improve the climate performance of buildings and urban environments before and after construction.

Build the actual application, not merely a development proposal.

---

# 1. PRODUCT IDENTITY

**Product:** UrbanClime  
**Tagline:** Measure. Predict. Simulate. Cool.

**Product positioning:**

UrbanClime is an integrated urban climate intelligence and climate-aware architectural design platform that enables users to:

1. Analyse land and its surrounding environment.
2. Design buildings and complete sites in 3D.
3. Design individual floors, rooms, walls, doors and windows.
4. Analyse sunlight, shadows and daylight.
5. Estimate room-by-room thermal performance.
6. Model roofs, gardens, roads, parking, vegetation and swimming pools.
7. Simulate outdoor microclimate and thermal comfort.
8. Compare alternative architectural designs.
9. Identify opportunities for reducing heat exposure and energy consumption.
10. Monitor real environmental conditions using IoT sensors.
11. Verify the performance of cooling interventions after construction.
12. Generate professional scientific and commercial reports.

The platform must combine two major product divisions:

### A. UrbanClime Design Studio

A climate-aware 3D architectural and site-design application.

### B. UrbanClime City Intelligence

A GIS-based urban heat monitoring, microclimate modelling and cooling intervention platform.

Both divisions must share the same project, location, geometry, weather, material, simulation and reporting infrastructure.

---

# 2. CORE DEVELOPMENT PHILOSOPHY

Follow these requirements throughout development.

- Build real functionality, not decorative UI.
- Use scientific calculations and established simulation software.
- Never present dummy data as real measurements.
- Never invent simulation results.
- Never display arbitrary heat gradients as scientifically calculated temperature.
- Never treat surface temperature, air temperature and mean radiant temperature as interchangeable.
- Use physical dimensions and consistent coordinate systems.
- Save every project and design revision.
- Maintain reproducible simulations.
- Use asynchronous background workers for computationally expensive operations.
- Make the application modular so individual simulation engines can be replaced or improved.
- Prefer free and open-source tools where commercially and legally suitable.
- Design the application for future multi-user, multi-organization and multi-city deployment.

If an advanced feature cannot yet be implemented, create its architecture, clearly label its availability as experimental or planned, and finish the working portions. Do not fake the missing functionality.

Do not attempt to generate the entire application in one enormous code dump. Work in tested implementation phases.

---

# 3. TECHNOLOGY STACK

Use the following primary architecture unless a technical limitation justifies a documented alternative.

## Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- shadcn/ui
- React Router
- Zustand
- TanStack Query
- Three.js
- React Three Fiber
- @react-three/drei
- MapLibre GL JS

## Backend

- Python
- FastAPI
- Pydantic
- SQLAlchemy
- Alembic
- PostgreSQL
- PostGIS
- Redis
- Celery or RQ for background processing

## Scientific and computational stack

- NumPy
- SciPy
- Pandas
- GeoPandas
- Rasterio
- GDAL
- Shapely
- PyProj
- pvlib where appropriate
- Radiance
- Honeybee
- Ladybug Tools
- EnergyPlus
- OpenStudio
- UMEP
- SOLWEIG
- ENVI-met as an optional external integration

## Infrastructure

- Docker
- Docker Compose
- Nginx or an equivalent reverse proxy
- S3-compatible object storage
- Automated testing
- CI/CD
- Application logging and monitoring

Keep the core API environment separate from specialised scientific engine environments.

---

# 4. APPLICATION ARCHITECTURE

Create a clean monorepo.

Suggested structure:

```text
UrbanClime/
│
├── apps/
│   └── web/
│       └── src/
│           ├── components/
│           ├── layouts/
│           ├── pages/
│           ├── features/
│           │   ├── auth/
│           │   ├── dashboard/
│           │   ├── projects/
│           │   ├── gis/
│           │   ├── design-studio/
│           │   ├── site-editor/
│           │   ├── building-editor/
│           │   ├── room-editor/
│           │   ├── materials/
│           │   ├── solar-analysis/
│           │   ├── daylight-analysis/
│           │   ├── building-energy/
│           │   ├── microclimate/
│           │   ├── city-intelligence/
│           │   ├── iot-monitoring/
│           │   ├── comparison/
│           │   └── reports/
│           │
│           ├── three/
│           │   ├── scene/
│           │   ├── geometry/
│           │   ├── objects/
│           │   ├── materials/
│           │   ├── interactions/
│           │   ├── controls/
│           │   └── overlays/
│           │
│           ├── stores/
│           ├── services/
│           ├── hooks/
│           └── types/
│
├── services/
│   ├── api/
│   │   ├── routes/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── database/
│   │   ├── auth/
│   │   └── main.py
│   │
│   └── simulation/
│       ├── geometry/
│       ├── solar/
│       ├── daylight/
│       ├── energy/
│       ├── microclimate/
│       ├── weather/
│       ├── raster/
│       ├── reporting/
│       └── adapters/
│
├── packages/
│   └── shared/
│
├── infrastructure/
│   ├── docker/
│   ├── nginx/
│   └── deployment/
│
├── docs/
│   ├── architecture/
│   ├── scientific-methodology/
│   ├── api/
│   └── development/
│
├── docker-compose.yml
├── README.md
└── .env.example
```

The architecture must be modular and maintainable.

---

# 5. USER AUTHENTICATION AND ORGANIZATION MANAGEMENT

Build a complete authentication system.

Features:

- Registration.
- Login.
- Logout.
- Password reset.
- Email verification.
- User profiles.
- Organization creation.
- Organization invitations.
- Team membership.
- Role-based access.
- Project permissions.

Roles:

- Platform administrator.
- Organization owner.
- Organization administrator.
- Project manager.
- Architect/designer.
- Analyst.
- Viewer.

Users must only access projects for which they have permission.

---

# 6. MAIN DASHBOARD

Create a professional SaaS dashboard.

Include:

- Total projects.
- Recent projects.
- Active simulations.
- Completed simulations.
- Monitoring stations.
- Recent reports.
- Usage statistics.
- Notifications.
- Organization information.
- Quick project creation.

Project creation must offer:

1. New site analysis.
2. New building design.
3. Existing building assessment.
4. Urban heat study.
5. IoT monitoring project.

Every project must be persisted in the database.

---

# 7. GIS AND LAND MANAGEMENT MODULE

This is the starting point of UrbanClime Design Studio.

Use MapLibre GL JS and PostGIS.

## Map features

- Interactive geographical map.
- Satellite imagery where legally and technically available.
- Street map.
- Terrain layers.
- Building footprint layers.
- Location search.
- Coordinate display.
- North direction.
- Zoom, pan and rotation.

## Land creation

Allow users to:

- Search for a location.
- Select geographical coordinates.
- Draw a plot polygon.
- Upload GeoJSON.
- Enter dimensions manually.
- Import supported CAD or GIS files as the import pipeline develops.
- Set the plot boundary.
- Calculate land area and perimeter.
- Save plot geometry.

Support appropriate measurement units, including metres, square metres, square feet, acres and hectares.

## Surrounding environment

Collect or allow manual creation of:

- Existing buildings.
- Nearby roads.
- Trees.
- Water bodies.
- Terrain.
- Elevation.
- Adjacent plots.
- Footpaths.
- Existing infrastructure.

Use OpenStreetMap or other appropriate geospatial data sources with caching, attribution and licence compliance.

If data is unavailable, let users add it manually.

Every geographical layer must preserve its source, acquisition date, coordinate reference system and resolution where applicable.

---

# 8. COMPLETE 3D URBANCLIME DESIGN STUDIO

This is the central product feature.

Build a professional, full-screen 3D architectural and site-design editor using Three.js and React Three Fiber.

The editor must use a consistent real-world metric coordinate system.

## 3D viewport

Implement:

- Perspective camera.
- Orthographic camera.
- Orbit.
- Pan.
- Zoom.
- Grid.
- Axes.
- North compass.
- Ground plane.
- Object selection.
- Move.
- Rotate.
- Scale.
- Multi-selection.
- Object snapping.
- Undo and redo.
- Keyboard shortcuts.
- Save and load.
- Design versioning.

## Site editor

Let users create and edit:

- Land boundaries.
- Terrain.
- Roads.
- Footpaths.
- Driveways.
- Parking.
- Boundary walls.
- Trees.
- Gardens.
- Lawns.
- Water bodies.
- Swimming pools.
- Outdoor structures.
- Solar carports.
- Outdoor seating.
- Street furniture.

## Building editor

Allow users to create:

- Building footprints.
- Multiple buildings.
- Multiple floors.
- Basements.
- Columns.
- Walls.
- Internal partitions.
- Doors.
- Windows.
- Balconies.
- Roofs.
- Terraces.
- Staircases.
- Corridors.
- Lift shafts.
- Skylights.
- Architectural shading structures.

## Floor editor

Provide:

- Floor selection.
- Floor duplication.
- Floor height.
- Floor visibility.
- Floor-specific layout.
- Room placement.
- Room partitioning.
- Floor plan view.
- 3D view.
- Section and cutaway views.

## Room editor

Each room must have:

- Unique ID.
- Room name.
- Floor number.
- Geometric boundary.
- Length.
- Width.
- Height.
- Volume.
- Orientation.
- External walls.
- Internal walls.
- Doors.
- Windows.
- Floor material.
- Wall materials.
- Ceiling material.
- Occupancy.
- Internal heat gains.
- Ventilation assumptions.
- HVAC configuration.

Support rooms such as:

- Bedrooms.
- Living rooms.
- Kitchens.
- Bathrooms.
- Study rooms.
- Offices.
- Classrooms.
- Conference rooms.
- Laboratories.
- Corridors.
- Utility rooms.

## Window and door editor

Each opening must include:

- Width.
- Height.
- Position.
- Wall association.
- Height from floor.
- Orientation.
- Frame material.
- Glazing configuration.
- Solar heat gain coefficient.
- Thermal transmittance.
- Shading device.
- Overhang.
- Fins.

## Material library

Build a reusable material database.

Include:

- Brick.
- Concrete.
- AAC.
- Insulated walls.
- RCC roofs.
- Cool roofs.
- Green roofs.
- Stone.
- Tiles.
- Wood.
- Asphalt.
- Permeable paving.
- Single glazing.
- Double glazing.
- Reflective glazing.
- Grass.
- Soil.
- Water.
- Vegetation.

Each material must support appropriate physical properties:

- Thermal conductivity.
- Density.
- Specific heat.
- Thickness.
- Solar absorptance.
- Reflectance.
- Emissivity.
- Thermal resistance.

Separate physical simulation properties from visual rendering properties.

## 3D object properties

Every object must have:

- A unique ID.
- Type.
- Geometric representation.
- Coordinates.
- Dimensions.
- Rotation.
- Material references.
- Parent/child relationships.
- Version information.

Maintain a canonical scene data model rather than using Three.js meshes as the only source of truth.

---

# 9. BUILDING AND SITE DESIGN SIMULATION

Implement the following engines as separate modules.

## A. Solar position and shadow analysis

Develop solar position calculations using a scientifically appropriate method or established library.

Inputs:

- Latitude.
- Longitude.
- Date.
- Time.
- Time zone.

Outputs:

- Solar altitude.
- Solar azimuth.
- Solar direction.
- Direct sunlight exposure.
- Shadow geometry.

Build:

- Sun-path diagrams.
- Time slider.
- Date selector.
- Seasonal comparisons.
- Animated sun position.
- Shadow visualisation.
- Surface sun-exposure maps.

Analyse the shadows created by:

- Buildings.
- Trees.
- Walls.
- Balconies.
- Pergolas.
- Rooftop structures.
- Nearby buildings.
- Other site objects.

Calculate sunlight exposure on selected surfaces using geometric ray tracing or appropriate sampling.

Do not confuse geometric direct-sun exposure with daylight illuminance.

## B. Room daylight analysis

Integrate Radiance through suitable Honeybee/Ladybug workflows.

Calculate:

- Daylight illuminance.
- Spatial daylight distribution.
- Daylight penetration.
- Annual daylight availability.
- Direct sunlight exposure.
- Glare indicators.
- Shading effectiveness.

Provide appropriate configurable metrics such as:

- sDA.
- ASE.
- UDI.
- DGP.

Generate room-specific daylight maps and results.

## C. Building thermal and energy simulation

Integrate EnergyPlus and OpenStudio.

Convert building geometry and construction properties into suitable simulation inputs.

Define thermal zones and provide:

- Room geometry.
- Construction materials.
- Windows.
- Doors.
- Occupancy schedules.
- Lighting loads.
- Equipment loads.
- Ventilation.
- Infiltration.
- HVAC systems.
- Weather conditions.

Calculate:

- Zone air temperature.
- Operative temperature.
- Cooling demand.
- Heating demand.
- Solar gains.
- HVAC energy consumption.
- Hourly and annual performance.

Provide room-level results only where the corresponding room is modelled as an independent thermal zone or is otherwise appropriately represented.

Do not claim to predict local temperature gradients within every corner of a room using a simple EnergyPlus zone model.

## D. Outdoor microclimate simulation

Integrate UMEP/SOLWEIG and provide an adapter for advanced ENVI-met simulations.

Analyse:

- Building shade.
- Tree shade.
- Surface materials.
- Ground conditions.
- Vegetation.
- Roads.
- Parking.
- Rooftops.
- Gardens.
- Swimming pools.
- Pedestrian environments.

Where the required meteorological and spatial inputs are available, calculate:

- Mean Radiant Temperature.
- Outdoor radiation.
- Shade availability.
- Outdoor thermal comfort.
- UTCI/PET where correctly configured.
- Surface temperature through appropriate methods.

Advanced airflow, humidity and evapotranspiration effects must only be represented when the selected model supports them and the necessary inputs are provided.

---

# 10. COMPREHENSIVE SITE ANALYSIS

For a selected land parcel, analyse the existing environment.

Consider:

- Surrounding building geometry.
- Building heights.
- Roads.
- Road direction.
- Traffic context.
- Tree cover.
- Open spaces.
- Nearby water.
- Terrain.
- Latitude.
- Longitude.
- Weather patterns.
- Solar orientation.
- Existing shadows.

Create:

- Existing site heat analysis.
- Solar exposure map.
- Shadow map.
- Vegetation map.
- Building density map.
- Site suitability indicators.
- Surrounding urban heat report.

Make the distinction between measured, remotely sensed and modelled information explicit.

---

# 11. CLIMATE-AWARE BUILDING DESIGN ASSISTANT

Create an intelligent assistant for architectural design.

The user should be able to request:

- Compare two building orientations.
- Improve a room's daylight.
- Reduce afternoon heat gain.
- Improve cross-ventilation.
- Increase outdoor shade.
- Compare window configurations.
- Improve roof performance.
- Find hot areas in a site.
- Optimise garden placement.
- Reduce cooling-energy demand.

The assistant must use the actual project geometry, simulation results, weather and user constraints.

It must never invent a simulated result.

Provide recommendations with:

- Explanation.
- Expected benefit.
- Trade-offs.
- Cost implications where available.
- Confidence and evidence.
- Link to the design object involved.

AI recommendations must be distinguished from verified physical simulation results.

---

# 12. DESIGN ALTERNATIVES AND OPTIMIZATION

Allow users to create multiple versions of one project.

Example:

- Design A: Standard construction.
- Design B: Improved shading and insulation.
- Design C: Larger green spaces and cool roofs.

Compare:

- Cooling energy.
- Heating energy.
- Indoor thermal conditions.
- Daylight availability.
- Solar exposure.
- Outdoor thermal comfort.
- Garden shade.
- Parking shade.
- Construction cost estimates.
- Maintenance requirements.

Build transparent rule-based recommendations first.

Later add multi-objective optimisation methods such as NSGA-II or Pareto optimisation.

Optimisation goals should be configurable and constrained by:

- Site area.
- Budget.
- Construction regulations.
- Building requirements.
- Minimum room dimensions.
- Accessibility.
- Design preferences.

Never promise that an automatically generated layout is legally compliant or structurally safe. Require validation by qualified architectural and engineering professionals.

---

# 13. URBANCLIME IOT MONITORING

Build an IoT subsystem based on ESP32 devices.

Initial hardware:

- ESP32.
- SHT31 temperature/humidity sensor.
- Radiation shield.
- Suitable power supply.
- Outdoor enclosure.

Expand later with:

- Wind speed.
- Solar radiation.
- Rainfall.
- Surface temperature.
- Additional microclimate sensors.

Requirements:

- Device registration.
- Unique device IDs.
- Secure communication.
- Sensor health checks.
- Timestamped readings.
- Location mapping.
- Data validation.
- Live charts.
- Historical analysis.
- CSV export.

Support MQTT or HTTPS ingestion.

Compare modelled results against real measurements.

Do not treat an uncalibrated low-cost sensor as a scientific reference instrument.

---

# 14. URBANCLIME CITY INTELLIGENCE

Build a city-scale GIS intelligence module.

Support:

- City selection.
- Satellite imagery.
- Landsat processing.
- Land Surface Temperature.
- NDVI.
- NDBI.
- Land-cover analysis.
- Population exposure.
- Green-space analysis.
- Built-up density.
- Historical comparison.
- Heat-risk prioritisation.
- Sensor observations.

Use suitable sources such as:

- Landsat.
- Copernicus.
- Google Earth Engine.
- OpenStreetMap.
- WorldPop.
- Appropriate meteorological sources.

Respect data licences and processing limits.

Make Patna, Bihar the initial pilot geography.

This module must not simply recreate existing city heat dashboards. Focus on integrating site-specific climate performance, field measurement and intervention verification.

---

# 15. COOLING INTERVENTION VERIFICATION

Make this one of UrbanClime's signature features.

Allow a customer to define an actual intervention:

- Tree plantation.
- Cool roof.
- Green roof.
- Shade structure.
- Reflective surface.
- Permeable paving.
- Garden development.
- Parking shade.

Record:

- Location.
- Installation date.
- Intervention type.
- Measurement period.
- Control location.
- Monitoring devices.
- Before-intervention data.
- After-intervention data.

Compare conditions using appropriate statistical methods.

Implement difference-in-differences or other suitable comparison methods when the study design supports them.

Report:

- Observed change.
- Predicted change.
- Measurement uncertainty.
- Environmental differences.
- Limitations.
- Estimated financial implications.

Never label a simulated improvement as a verified real-world improvement.

---

# 16. SIMULATION JOB MANAGEMENT

Design a common simulation framework.

Every simulation must have:

- Job ID.
- Project ID.
- Design version ID.
- Engine name.
- Engine version.
- Input file references.
- Weather data reference.
- Model assumptions.
- Requested metrics.
- Start time.
- End time.
- Status.
- Error information.
- Output file references.

Statuses:

- Queued.
- Validating.
- Running.
- Completed.
- Failed.
- Cancelled.

Requirements:

- Background processing.
- Progress updates where available.
- Job retries.
- Job cancellation.
- Timeouts.
- Error logs.
- Output validation.
- Reproducibility.
- Resource management.

Never run heavyweight simulation engines synchronously inside ordinary HTTP request handlers.

Keep simulation worker dependencies isolated in Docker images or dedicated environments.

---

# 17. VISUALIZATION AND RESULTS DASHBOARD

Create an advanced 3D analysis interface.

When users select an analysis mode, the 3D model must show the appropriate results.

Modes:

1. Normal 3D.
2. Solar and shadows.
3. Direct sunlight exposure.
4. Indoor daylight.
5. Indoor thermal analysis.
6. Solar heat gain.
7. Surface heat analysis.
8. Outdoor thermal comfort.
9. Vegetation and shade.
10. Wind analysis when available.

Provide:

- Colour legends.
- Units.
- Date and time.
- Scenario selector.
- Room selector.
- Floor selector.
- Simulation status.
- Transparency controls.
- Layer toggles.
- Side-by-side comparisons.
- Time-series charts.

All heat maps must display their variable, unit, temporal period, spatial resolution and source.

---

# 18. REPORT GENERATION

Build professional PDF and downloadable data reports.

Reports must include:

## Site report

- Project location.
- Land dimensions.
- Surrounding context.
- Existing vegetation.
- Roads.
- Site analysis.

## Architectural report

- 3D building model.
- Floor plans.
- Room dimensions.
- Building orientation.
- Windows.
- Material schedule.

## Climate report

- Sun-path analysis.
- Shadows.
- Direct sunlight.
- Daylight metrics.
- Room thermal performance.
- Cooling energy.
- Outdoor climate analysis.
- Thermal comfort.

## Design comparison report

- Design alternatives.
- Differences.
- Advantages.
- Disadvantages.
- Cost assumptions.
- Environmental performance.

## Scientific appendix

- Data sources.
- Simulation engine.
- Engine version.
- Input parameters.
- Weather data.
- Material properties.
- Assumptions.
- Validation methods.
- Error metrics.
- Uncertainty.
- Limitations.

---

# 19. PROFESSIONAL UI/UX REQUIREMENTS

Design UrbanClime as a premium technical SaaS application.

The experience must feel like a combination of:

- Professional GIS software.
- Architectural BIM software.
- Building simulation software.
- Modern analytics dashboards.
- Scientific research tools.

Use:

- Clean navigation.
- Professional typography.
- Consistent design tokens.
- Subtle animations.
- Responsive layouts.
- Proper empty states.
- Clear loading states.
- Contextual tooltips.
- Keyboard shortcuts.
- Undo/redo.
- Accessible controls.

The 3D editor should have:

**Left toolbar:** Design tools and object library.

**Center:** Main 3D viewport.

**Right panel:** Properties, materials and selected object details.

**Top toolbar:** Project, save, undo, redo, units and simulation actions.

**Bottom panel:** Timeline, analysis status and measurement information.

Do not overcrowd the dashboard. Use progressive disclosure and context-specific properties.

The 3D viewport should receive sufficient screen space.

---

# 20. DATABASE DESIGN

Build a scalable relational schema covering:

- Users.
- Organizations.
- Organization memberships.
- Projects.
- Sites.
- Geometries.
- Buildings.
- Floors.
- Rooms.
- Walls.
- Openings.
- Materials.
- Construction assemblies.
- Trees.
- Roads.
- Parking.
- Gardens.
- Pools.
- Site objects.
- Design revisions.
- Weather datasets.
- Simulation jobs.
- Simulation outputs.
- Simulation assumptions.
- Monitoring devices.
- Sensor readings.
- Interventions.
- Reports.
- Subscriptions.
- Billing records.
- Audit logs.

Use:

- UUID primary keys.
- Foreign key constraints.
- Spatial indexes.
- PostGIS geometry types.
- Database migrations.
- Proper timestamps.
- Organization-level access control.

Store large geometry, simulation and raster files in object storage and retain their references and metadata in PostgreSQL.

---

# 21. SCIENTIFIC DATA INTEGRITY

This section is mandatory.

Every modelled result must preserve:

1. Calculation method.
2. Input geometry.
3. Input materials.
4. Location.
5. Weather conditions.
6. Time period.
7. Model version.
8. Assumptions.
9. Spatial resolution.
10. Temporal resolution.
11. Validation status.

Keep separate variables for:

- Land Surface Temperature.
- Near-surface air temperature.
- Indoor air temperature.
- Operative temperature.
- Mean Radiant Temperature.
- Surface temperature.
- Relative humidity.
- Solar irradiance.
- Daylight illuminance.

Never use one variable as a substitute for another.

A room-level temperature prediction must come from an appropriate building thermal model. A detailed room temperature distribution would require a more sophisticated airflow and heat-transfer model.

Provide uncertainty and validation reporting whenever possible.

---

# 22. SECURITY AND PRODUCTION READINESS

Implement:

- Secure authentication.
- Password hashing.
- Role-based permissions.
- Organization isolation.
- Input validation.
- API rate limiting.
- File upload validation.
- Secure storage.
- Signed file URLs.
- Audit logs.
- Database backups.
- Error reporting.
- Health checks.
- HTTPS.
- Dependency management.

Prevent unauthorized project access.

Do not expose sensitive environmental or customer design files publicly.

---

# 23. TESTING REQUIREMENTS

Write actual automated tests.

## Frontend

- Component tests.
- Project creation tests.
- Geometry interaction tests.
- State persistence tests.
- API integration tests.

## Backend

- Authentication tests.
- Database tests.
- Project ownership tests.
- Spatial API tests.
- Simulation job tests.

## 3D geometry

- Real-world dimension tests.
- Object transformation tests.
- Save/load tests.
- Geometry validity tests.

## Scientific engines

- Solar calculation benchmarks.
- Shadow geometry tests.
- Radiance reference cases.
- EnergyPlus validation cases.
- SOLWEIG benchmark workflows.
- Sensor calibration tests.

## End-to-end

Test the complete workflow:

1. Register user.
2. Create project.
3. Draw land.
4. Add a building.
5. Create floors.
6. Create rooms.
7. Add windows.
8. Add landscape.
9. Save design.
10. Run sunlight analysis.
11. Run daylight analysis when integrated.
12. Run thermal analysis when integrated.
13. Compare designs.
14. Generate report.

---

# 24. DEVELOPMENT PHASES

Build in these phases.

## Phase 0 — Repository inspection and architecture

Inspect the existing repository and existing code before changing anything.

Create:

- Architecture documentation.
- Development setup.
- Project conventions.
- Database design.
- API standards.
- Simulation architecture.
- Implementation roadmap.

Do not overwrite functioning code without justification.

## Phase 1 — Working application foundation

Implement:

- Authentication.
- Dashboard.
- Projects.
- Organizations.
- Database.
- API.
- File storage.

Acceptance criterion: A user can create and reopen a project.

## Phase 2 — GIS and land management

Implement:

- MapLibre.
- Search.
- Coordinates.
- Plot drawing.
- GeoJSON.
- PostGIS.
- Surrounding geography.

Acceptance criterion: A real plot can be created, saved and reopened.

## Phase 3 — 3D design foundation

Implement:

- 3D viewport.
- Camera.
- Grid.
- Land surface.
- Building footprints.
- Floors.
- Walls.
- Rooms.
- Doors.
- Windows.
- Materials.

Acceptance criterion: An editable multi-room building can be saved and restored.

## Phase 4 — Site objects

Implement:

- Gardens.
- Trees.
- Roads.
- Parking.
- Terrace.
- Swimming pool.
- Boundary walls.
- Outdoor elements.

Acceptance criterion: A complete site can be designed in 3D.

## Phase 5 — Solar and shadow analysis

Implement:

- Solar position.
- Sun path.
- Shadow casting.
- Time controls.
- Surface exposure.
- Shadow comparison.

Acceptance criterion: Moving a building or tree changes the simulated shadows correctly.

## Phase 6 — Indoor daylight

Implement Radiance/Honeybee integration.

Acceptance criterion: A room with real geometry and glazing can be analysed for daylight.

## Phase 7 — Building thermal simulation

Implement EnergyPlus/OpenStudio integration.

Acceptance criterion: A valid thermal zone returns hourly simulation outputs.

## Phase 8 — Outdoor microclimate

Integrate UMEP/SOLWEIG and provide advanced model adapters.

Acceptance criterion: A valid site model and required weather inputs produce properly labelled outdoor analysis results.

## Phase 9 — IoT monitoring

Implement device management, sensor ingestion and monitoring dashboard.

Acceptance criterion: Real sensor readings appear in the application.

## Phase 10 — Design comparison and optimization

Implement alternative scenarios and multi-objective comparison.

Acceptance criterion: Users can compare two or more independently simulated design alternatives.

## Phase 11 — City intelligence

Implement satellite processing and urban heat analysis.

Acceptance criterion: A geographical study area can produce a traceable and documented heat-analysis dataset.

## Phase 12 — Reporting and commercialization

Implement reports, subscription management, permissions and deployment.

Acceptance criterion: A customer can complete a project and export a professional, reproducible report.

---

# 25. PRIORITY ORDER AND DEVELOPMENT DISCIPLINE

Do not attempt to implement all 12 phases in one pass.

Begin with Phase 0 and continue in order.

For every phase:

1. Inspect the existing code.
2. Identify what is already implemented.
3. Define the implementation tasks.
4. Make the smallest coherent set of changes.
5. Run the application.
6. Run automated tests.
7. Fix failures.
8. Verify acceptance criteria.
9. Update documentation.
10. Commit changes with a meaningful Git message.
11. Report completed and remaining tasks.

Never claim a feature is complete just because its UI exists.

Create an implementation status matrix with:

- Not started.
- In progress.
- Implemented.
- Tested.
- Validated.

Separate UI implementation from scientific engine integration and scientific validation.

If an external engine is unavailable in the current environment, implement a proper adapter interface and document the exact missing dependency. Do not silently substitute mock calculations.

---

# 26. FIRST IMPLEMENTATION ASSIGNMENT

Start building now.

Your first assignment is:

### A. Inspect the repository

- Inspect directory structure.
- Inspect installed dependencies.
- Inspect existing components.
- Inspect environment configuration.
- Inspect existing database.
- Inspect available scripts.
- Identify anything reusable.

### B. Create the foundation

Set up:

- React + TypeScript + Vite.
- FastAPI.
- PostgreSQL + PostGIS.
- SQLAlchemy.
- Alembic.
- Docker Compose.
- Redis.
- Shared frontend types.
- Environment configuration.
- Basic authentication architecture.

### C. Build the first application screens

- Login.
- Dashboard.
- Projects.
- Create project.
- Project details.
- Site map.

### D. Build the first end-to-end feature

A user must be able to:

1. Sign in.
2. Create a project.
3. Open its map.
4. Draw a land boundary.
5. See calculated dimensions and area.
6. Save the plot.
7. Reload the project and see the same boundary.

### E. Verify

Run the frontend, backend and database.

Run automated tests.

Fix all blocking issues.

Update README.md with actual setup instructions.

Do not move to advanced 3D or climate simulation before this workflow is stable.

---

# 27. FINAL PRODUCT VISION

The completed UrbanClime platform should support the following experience:

A real-estate developer purchases an empty plot.

They open UrbanClime and import its boundaries.

The application understands the location, land shape, north direction, nearby buildings, roads, surrounding terrain and weather conditions.

The developer opens Design Studio and constructs the proposed site:

- Building footprint.
- Multiple floors.
- Individual rooms.
- Walls.
- Windows.
- Doors.
- Materials.
- Garden.
- Trees.
- Parking.
- Terrace.
- Swimming pool.
- Roads.
- Outdoor structures.

The developer runs the solar simulation and sees the movement of the sun and shadows.

They examine sunlight entering every room, daylight availability, window performance, outdoor shade, room thermal behaviour and energy consumption using the appropriate scientific engines.

They compare alternative building orientations, window designs, roof systems, materials, tree placement and landscape configurations.

UrbanClime produces a professional report describing which alternative performs better, how much cooling energy may be saved, what assumptions were used, and which results have been validated.

After construction, IoT monitoring stations can record actual environmental conditions and help verify the effects of cooling interventions.

The same platform can subsequently support campuses, residential complexes, commercial developments, industrial facilities and city-level climate planning.

**The ultimate objective is to make UrbanClime a commercially viable climate-tech platform that helps people design buildings and cities for better environmental performance before construction and measure their actual performance afterwards.**

---

# YOUR FIRST INSTRUCTION

Do not merely explain how you would build UrbanClime.

Inspect the available codebase and start implementing Phase 0 and Phase 1.

Work directly in the repository. Preserve existing working functionality. Create real files, real APIs, real database migrations, real interfaces and tests.

When Phase 1 is complete, provide:

1. What was built.
2. Files and folders created.
3. Database migrations.
4. APIs created.
5. Commands to run the application.
6. Tests executed and their results.
7. Remaining work.

Then proceed to the next phase using the same disciplined process.

**Build UrbanClime as a real, scalable product—not a collection of screenshots or disconnected demonstrations.**
