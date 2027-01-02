# Op reference

Made from the edit registry by `python map.py ops --write` (engine/op_reference.py); don't edit by hand.

An op is one edit as JSON, e.g. `{"op": "move", "provinces": ["x28CEC2"], "to": "STATE_POSEN"}`. The browser sends ops to `/api/edit/op`; on the command line, `python map.py edit ops edits.json` takes a list of them. A field with a default may be left out; when a field an edit needs is missing or wrong, the edit says so in plain words and changes nothing. Only the fields an edit's own function reads are listed; an edit can pass the op on to shared helpers that read more (the module says which).

46 edits in 18 feature modules.

## state_ops

Making, merging and removing states (part of the Workspace in edits.py).

### `give`

- `country`
- `pops` (default `"share"`)
- `provinces`

Test card steps: its own.

Example:

```json
{"op": "give", "provinces": ["x178C99", "x55FD02"], "country": "DDR", "pops": "share"}
```

### `locator`

- `kind`
- `province`
- `state`

Test card steps: its own.

Example:

```json
{"op": "locator", "state": "STATE_BRANDENBURG", "kind": "wood", "province": "x61C0A0"}
```

### `merge`

- `from`
- `into`

Test card steps: its own.

Example:

```json
{"op": "merge", "from": "STATE_POSEN", "into": "STATE_GREATER_POLAND"}
```

### `merge_many`

- `from`
- `into`

Test card steps: its own.

### `move`

- `merging`
- `pops` (default `"share"`)
- `provinces`
- `to`

Test card steps: its own.

Example:

```json
{"op": "move", "provinces": ["x28CEC2", "x514C51"], "to": "STATE_POSEN", "pops": "share"}
```

### `new_state`

- `building_share`
- `key`
- `name`
- `pop_share`
- `pops` (default `"share"`)
- `provinces`

Test card steps: its own.

Example:

```json
{"op": "new_state", "key": "STATE_LOWER_LUSATIA", "name": "Lower Lusatia", "provinces": ["x76EF4E", "x82F9A8", "xDF4020"], "pops": "share"}
```

### `picture_place`

Locator editor (drag the pictures). Put one map picture where it was dropped: {"id": state id, "kind": "city", "x": map x, "z": map z (from the bottom)}. The height is kept. If it lands on another province of the same state, that province becomes the state's locator of that kind, so the picture and its locator stay together. Dropping it on another state's land is refused.

- `id`
- `kind`
- `x`
- `z`

Test card steps: its own.

Example:

```json
{"op": "picture_place", "id": 65, "kind": "city", "state": "STATE_BRANDENBURG", "x": 4409.95166, "z": 2831.651123}
```

### `pictures`

- no fields

Test card steps: its own.

Example:

```json
{"op": "pictures"}
```

### `pictures_move`

Put map pictures at new positions: {"moves": [{"id", "kind", "x", "z"}]} (height kept).

- `moves`

Test card steps: its own.

Example:

```json
{"op": "pictures_move", "moves": [{"id": 49, "kind": "city", "x": 4234, "z": 2752}, {"id": 68, "kind": "city", "x": 4289, "z": 2729}, {"id": 238, "kind": "city", "x": 4442, "z": 1770}, {"id": 511, "kind": "city", "x": 6797, "z": 2402}, {"id": 922, "kind": "city", "x": 4674, "z": 2677}, {"id": 1030, "kind": "city", "x": 6918, "z": 2078}, {"id": 3159, "kind": "city", "x": 4415, "z": 2828}, {"id": 224, "kind": "farm", "x": 4986, "z": 1324}, {"id": 409, "kind": "farm", "x": 4921, "z": 2349}, {"id": 512, "kind": "farm", "x": 6839, "z": 2276}, {"id": 912, "kind": "farm", "x": 6623, "z": 1362}, {"id": 3159, "kind": "farm", "x": 4427, "z": 2816}, {"id": 65, "kind": "mine", "x": 4407, "z": 2822}, {"id": 330, "kind": "mine", "x": 1735, "z": 2116}, {"id": 367, "kind": "mine", "x": 2377, "z": 1244}, {"id": 544, "kind": "mine", "x": 6523, "z": 1371}, {"id": 587, "kind": "mine", "x": 4437, "z": 2195}, {"id": 921, "kind": "mine", "x": 6124, "z": 2145}, {"id": 1030, "kind": "mine", "x": 7041, "z": 2170}, {"id": 65, "kind": "wood", "x": 4389, "z": 2839}, {"id": 584, "kind": "wood", "x": 4251, "z": 2806}, {"id": 587, "kind": "wood", "x": 4336, "z": 2105}, {"id": 921, "kind": "wood", "x": 6131, "z": 2146}, {"id": 180, "kind": "port", "x": 4831, "z": 2230}]}
```

### `remove_state`

- `state`

Test card steps: its own.

Example:

```json
{"op": "remove_state", "state": "STATE_TEST_NEW"}
```

## hub_ops

Hub names: the names of a state's city, port, farm, mine and wood pictures (part of the Workspace).

### `hub_names`

- `culture`
- `names`
- `remove`
- `state`

Test card steps: its own.

Example:

```json
{"op": "hub_names", "state": "STATE_LOWER_LUSATIA", "culture": null, "names": {"city": "Cottbus", "farm": "Lübben", "mine": "Senftenberg", "wood": "Spremberg"}}
```

## province_ops

Province edits: split a province along a line, paint (a new province, or move a border), merge.

### `import_provinces`

Import an external provinces.png (cached by SHA-1 or from a local path) as one undoable edit, optionally cleaning anti-aliasing fringes and syncing new/removed provinces and locators.

- `aa_max_px` (default `3`)
- `clean_aa` (default `false`)
- `filename`
- `import_sha1`
- `path`
- `sync` (default `true`)

Test card steps: its own.

### `merge_provinces`

- `from`
- `into`

Test card steps: its own.

Example:

```json
{"op": "merge_provinces", "from": ["x069CFB"], "into": "x61C0A0"}
```

### `paint`

- `border`
- `inside`
- `points`
- `radius` (default `2`)
- `target`

Test card steps: its own.

Example:

```json
{"op": "paint", "target": "new", "inside": "x069CFB", "points": [[4410.5, 765.5]], "radius": 3}
```

### `split_line`

- `a`
- `b`
- `new_side` (default `"smaller"`)
- `provinces`

Test card steps: its own.

Example:

```json
{"op": "split_line", "provinces": ["xF8D457"], "a": [4405.5, 760], "b": [4405.5, 800], "new_side": "west", "_new": {"xF8D457": "x43E776"}}
```

## trait_ops

State traits: add them to states, take them off, make new ones, change or delete them.

### `delete_trait`

- `key`

Test card steps: its own.

Example:

```json
{"op": "delete_trait", "key": "state_trait_berlin_lakes"}
```

### `trait`

- `key`
- `name`
- `new`
- `states`

Test card steps: its own.

Example:

```json
{"op": "trait", "new": true, "key": "state_trait_berlin_lakes", "name": "Berlin Lakes", "icon": "gfx/interface/icons/state_trait_icons/river.dds", "modifiers": {"state_infrastructure_add": "10", "state_migration_pull_mult": "0.1"}, "tech_modifiers": [{"technologies": ["academia"], "modifiers": {"state_construction_mult": "0.05"}}], "states": ["STATE_BRANDENBURG"]}
```

### `traits`

- `add`
- `remove`
- `state`

Test card steps: its own.

Example:

```json
{"op": "traits", "state": "STATE_BRANDENBURG", "remove": ["state_trait_oder_river"]}
```

## water_ops

Lakes into sea, and sea into lakes (part of the Workspace in edits.py).

### `water`

- `provinces`
- `to`

Test card steps: its own.

Example:

```json
{"op": "water", "provinces": ["x1ECBFD", "x1CFDFD", "x1DCBCB", "x1BDFFD", "x1ACBFD"], "to": "sea", "new": {"key": "STATE_GREAT_LAKES", "name": "Great Lakes"}}
```

## strait_ops

Straits and canals between two sea provinces (part of the Workspace in edits.py).

### `delete_strait`

- `key`

Test card steps: its own.

Example:

```json
{"op": "delete_strait", "key": "strait_mackinac"}
```

### `strait`

- `from` (default `""`)
- `full_control`
- `grievance_mult`
- `key`
- `kind`
- `land`
- `name`
- `start`
- `stop`
- `to` (default `""`)

Test card steps: its own.

Example:

```json
{"op": "strait", "from": "x1ACBFD", "to": "x74FBFB", "kind": "canal", "name": "St. Lawrence Canal", "key": "st_lawrence", "start": [2369, 1017], "stop": [2481, 950], "land": ["x80F104", "xD84B92"], "full_control": false}
```

### `strait_ends`

{"op": "strait_ends", "type": "canal_hormuz", "start": [x, y], "stop": [x, y]} (map pixels, y from the TOP). Rewrites start_x/start_y/stop_x/stop_y of the adjacencies.csv row(s) of that type; the rest of the row stays.

- `start`
- `stop`
- `type`

Test card steps: its own.

Example:

```json
{"op": "strait_ends", "type": "canal_hormuz", "stop": [5380, 1478]}
```

## canal_ops

Canal routes and canal models (part of the Workspace in edits.py).

### `canal_building`

{"building": key of an existing building, or "new": {"key", "name"}; "strait"; "canal" (route key, for the model); "state"; "buildable"; "name" (shown name); "built": {"country", "pm"} or null}.

- `buildable`
- `building`
- `built`
- `canal`
- `name`
- `new`
- `pmg`
- `state`
- `strait`

Test card steps: its own.

Example:

```json
{"op": "canal_building", "building": "building_beauharnois_strait", "strait": "canal_st_lawrence", "canal": "st_lawrence", "state": "STATE_QUEBEC", "buildable": false, "name": "Beauharnois Canal", "built": {"country": "CAN"}}
```

### `canal_model`

- `gates`
- `key`
- `model`
- `points`
- `width`

Test card steps: its own.

Example:

```json
{"op": "canal_model", "key": "st_lawrence", "points": [[2369, 1017], [2372.26, 1014.68], [2374.78, 1011.57], [2375.49, 1007.65], [2375.5, 1003.63], [2375.5, 999.6], [2375.59, 995.58], [2377.29, 992.03], [2380.49, 989.6], [2384.28, 988.31], [2388.05, 986.91], [2392.03, 986.5], [2396.06, 986.51], [2400.04, 987.01], [2404.03, 987.49], [2408.05, 987.5], [2412.08, 987.49], [2416.05, 986.93], [2419.75, 985.37], [2423.25, 983.39], [2425.95, 980.44], [2428.12, 977.07], [2430.9, 974.15], [2434.12, 971.77], [2437.73, 969.99], [2441.45, 968.53], [2445.22, 967.18], [2448.42, 964.75], [2451.83, 962.63], [2455.57, 961.15], [2459.4, 959.92], [2463.3, 958.94], [2467.22, 958.01], [2470.9, 956.39], [2474.56, 954.72], [2478.02, 952.68], [2481, 950]], "model": "blender", "width": 1, "gates": 6}
```

### `canal_model_remove`

- `key`

Test card steps: its own.

Example:

```json
{"op": "canal_model_remove", "key": "welland"}
```

## port_ops

A port for a state on the shore (part of the Workspace in edits.py).

### `port`

- `angle`
- `at`
- `province`
- `sea`
- `state`

Test card steps: its own.

Example:

```json
{"op": "port", "state": "STATE_MINNESOTA"}
```

## lane_ops

Sea lanes: route points for ships in sea provinces that have none (part of the Workspace in edits.py).

### `sea_lanes`

- `provinces`

Test card steps: its own.

Example:

```json
{"op": "sea_lanes", "provinces": ["x1ECBFD", "x1DCBCB", "x1CFDFD", "x1BDFFD", "x1ACBFD"]}
```

### `sea_lanes_rebuild`

Rebuild the naval_network.txt sea-node lattice for existing sea province(s) at a chosen spacing (4-16 px), keeping all other sea zones, harbor nodes, and sea_from_spline anchors intact and re-indexed cleanly.

- `provinces`
- `spacing` (default `6`)

Test card steps: its own.

## spline_ops

Naval splines: the dashed sea lanes ships actually sail along (part of the Workspace in edits.py).

### `naval_splines`

- `provinces`

Test card steps: its own.

Example:

```json
{"op": "naval_splines", "provinces": ["x1ACBFD", "x1BDFFD", "x1CFDFD", "x1DCBCB", "x1ECBFD"]}
```

### `naval_splines_density`

Resample T_NAVAL & T_COASTAL spline strips attached to selected sea zone(s) to a new midpoint spacing. Strictly preserves Victoria 3's 1-hub-per-sea-state invariant (endpoints stay untouched).

- `provinces`
- `spacing` (default `12`)

Test card steps: its own.

## state_value_ops

Quick state edits: a state's name, its numbers, and its homelands and claims (part of the Workspace in edits.py).

### `state_name`

- `name`
- `state`

Test card steps: its own.

Example:

```json
{"op": "state_name", "state": "STATE_ILLINOIS", "name": "Illinois Test"}
```

### `state_people`

- `claims`
- `homelands`
- `state`

Test card steps: its own.

Example:

```json
{"op": "state_people", "state": "STATE_ILLINOIS", "homelands": ["american", "irish"], "claims": ["CAN"]}
```

### `state_values`

- `arable_land`
- `arable_resources`
- `capped`
- `naval_exit_id`
- `resources`
- `state`
- `subsistence_building`

Test card steps: its own.

Example:

```json
{"op": "state_values", "state": "STATE_ILLINOIS", "arable_land": "340", "arable_resources": ["building_maize_farm", "building_livestock_ranch", "building_tobacco_plantation", "building_vineyard", "building_logging_camp", "building_wheat_farm"], "capped": {"building_coal_mine": "60", "building_wind_farm": "40", "building_solar_farm": "60"}, "resources": [{"type": "building_lead_mine", "discovered": "26", "undiscovered": "91"}, {"type": "building_oil_rig", "discovered": "0", "undiscovered": "10"}], "subsistence_building": "building_subsistence_farm", "naval_exit_id": 3163}
```

## damage_ops

War damage follows split states (part of the Workspace in edits.py).

### `war_damage_fix`

- `states`

Test card steps: its own.

Example:

```json
{"op": "war_damage_fix"}
```

## subdivide_ops

More provinces: cut each selected land province into pieces of about a chosen size (part of the Workspace).

### `subdivide`

- `provinces`
- `size`

Test card steps: its own.

Example:

```json
{"op": "subdivide", "provinces": ["x069CFB"], "size": 20}
```

### `tidy_slivers`

- `max_px`
- `provinces`

Test card steps: its own.

Example:

```json
{"op": "tidy_slivers", "max_px": 40, "provinces": ["x069CFB", "x43E776", "x60BF20", "x61C0A0", "x82F715", "x83B1A8", "x9B9076", "x9E7304", "xA040A0", "xA41EDD", "xA65DA6", "xB90BFF", "xF77289", "xF8D457"]}
```

## terrain_ops

Terrain painter: set the terrain type of selected land provinces (part of the Workspace in edits.py).

### `terrain`

- `provinces`
- `terrain`

Test card steps: its own.

Example:

```json
{"op": "terrain", "provinces": ["x069CFB", "x61C0A0"], "terrain": "hills"}
```

## people_ops

Pops and buildings editor (part of the Workspace in edits.py): edit what's there, per state and owner; templates are parked.

### `state_buildings`

- `buildings`
- `state`
- `tag`

Test card steps: its own.

Example:

```json
{"op": "state_buildings", "state": "STATE_BRANDENBURG", "tag": "DDR", "buildings": [{"id": "0:0", "building": "building_rye_farm", "levels": [5], "add": []}, {"id": "0:1", "building": "building_government_administration", "levels": [7], "add": []}, {"id": "0:2", "building": "building_motor_industry", "levels": [8], "add": []}, {"id": "0:3", "building": "building_cement_plants", "levels": [1], "add": []}, {"id": "0:4", "building": "building_combustion_plant", "levels": [4], "add": []}, {"id": "0:5", "building": "building_skyscraper", "levels": [12], "add": []}, {"id": "0:6", "building": "building_railway", "levels": [6], "add": []}, {"id": "0:7", "building": "building_coal_mine", "levels": [4], "add": []}, {"id": "0:8", "building": "building_livestock_ranch", "levels": [4], "add": []}, {"id": "0:9", "building": "building_airport", "levels": [1], "add": []}, {"id": "0:10", "building": "building_electronic_components_manufactories", "levels": [1], "add": []}, {"id": "0:11", "building": "building_beverage_industries", "levels": [2], "add": []}, {"id": "0:12", "building": "building_oil_rig", "levels": [1], "add": []}, {"id": "0:13", "building": "building_food_industry", "levels": [9], "add": []}, {"id": "0:14", "building": "building_trade_center", "levels": [17], "add": []}, {"id": "0:15", "building": "building_service_sectors", "levels": [12], "add": []}, {"id": "0:16", "building": "building_banks", "levels": [2], "add": []}, {"id": "0:17", "building": "building_glassworks", "levels": [2], "add": []}, {"id": "0:18", "building": "building_furniture_manufactories", "levels": [4], "add": []}, {"id": "0:19", "building": "building_university", "levels": [1], "add": []}, {"id": "0:20", "building": "building_automobile_manufactories", "levels": [1], "add": []}, {"id": "0:21", "building": "building_textile_manufactories", "levels": [6], "add": []}, {"id": "0:22", "building": "building_tool_manufactories", "levels": [4], "add": []}, {"id": "0:23", "building": "building_oil_refineries", "levels": [1], "add": []}, {"id": "0:24", "building": "building_steelworks", "levels": [1], "add": []}, {"id": "0:25", "building": "building_telecommunications", "levels": [3], "add": []}, {"id": "0:26", "building": "building_hotels", "levels": [4], "add": []}, {"id": "0:27", "building": "building_construction_sector", "levels": [3], "add": []}, {"id": "0:28", "building": "building_plastic_refineries", "levels": [2], "add": []}, {"id": "0:29", "building": "building_aluminum_refinery", "levels": [1], "add": []}, {"id": "0:30", "building": "building_chemical_plants", "levels": [1], "add": []}, {"id": "0:31", "building": "building_pharmaceutical_industry", "levels": [1], "add": []}, {"id": "0:32", "building": "building_media_industry", "levels": [1], "add": []}, {"id": "0:33", "building": "building_hydroelectric_power_plant", "levels": [1], "add": []}, {"building": "building_wheat_farm", "owners": [{"kind": "country", "country": "DDR", "levels": 2}]}]}
```

### `state_pops`

- `pops`
- `state`
- `tag`

Test card steps: its own.

Example:

```json
{"op": "state_pops", "state": "STATE_BRANDENBURG", "tag": "DDR", "pops": [{"i": 0, "culture": "north_german", "religion": "protestant", "size": 784009}, {"i": 1, "culture": "north_german", "religion": "atheist", "size": 205324}, {"i": 2, "culture": "north_german", "religion": "catholic", "size": 76237}, {"i": null, "culture": "polish", "religion": "catholic", "size": 1234}]}
```

## fix_ops

"Fix it for me" buttons on problems (part of the Workspace in edits.py).

### `fix`

- `fixes`

Test card steps: its own.

Example:

```json
{"op": "fix", "fixes": [{"fix": "war_damage", "state": "STATE_WALLONIA"}]}
```

## road_ops

Roads and railways between states (part of the Workspace in edits.py). PLAN.md Next list item 6.

### `road`

- `from`
- `from_kind`
- `points`
- `to`
- `to_kind`
- `type`

Test card steps: its own.

Example:

```json
{"op": "road", "type": "railway", "from": "STATE_YEMEN", "from_kind": "port", "to": "STATE_HEDJAZ", "to_kind": "port", "points": [[5111.5, 1810.5], [5097.5, 1810.5], [5086.5, 1799.5], [5086.5, 1785.5], [5079.5, 1771.5], [5078.5, 1757.5], [5074.5, 1743.5], [5074.5, 1729.5], [5070.5, 1715.5], [5055.6, 1696.88]]}
```

### `road_remove`

- `from`
- `from_kind`
- `to`
- `to_kind`

Test card steps: its own.

Example:

```json
{"op": "road_remove", "from": "STATE_YEMEN", "from_kind": "port", "to": "STATE_HEDJAZ", "to_kind": "port"}
```

### `roads_connect`

- `neighbours`
- `state`
- `type`

Test card steps: its own.

Example:

```json
{"op": "roads_connect", "state": "STATE_YEMEN", "type": "road", "neighbours": ["STATE_NEJD"]}
```

### `roads_redo`

{"op": "roads_redo", "state": "STATE_A", "detours": "keep" | "take"} Every road and railway at the state's spots (to neighbours and inside the state) gets a fresh path from road_suggest, which follows the ground; each keeps its two ends and its kind. With "keep" (the default) a new path more than DETOUR times as long as the old one is not used and the old path stays.

- `detours`
- `state`

Test card steps: its own.

Example:

```json
{"op": "roads_redo", "state": "STATE_YEMEN"}
```

## city_layout_ops

City layout, building scale, growth caps, road-avoidance scoring & road/railway ribbon width.

### `city_scale`

- `defines`
- `spline_widths`

Test card steps: its own.

### `city_type_growth`

- `apply_to_type`
- `keys`
- `offsets`

Test card steps: its own.

## Fix it for me

Kinds of problem with a "Fix it for me" button, and the function behind each:

- `locator`: `FixOps._fix_locator`
- `picture`: `FixOps._fix_picture`
- `pieces`: `FixOps._fix_pieces`
- `pops`: `FixOps._fix_pops`
- `port`: `FixOps._fix_port`
- `war_damage`: `FixOps._fix_war_damage`

## Addresses the features add

| Address | Method | Needs |
| --- | --- | --- |
| `/api/blender/status` | GET | nothing |
| `/api/canal/routes` | GET | an editable mod |
| `/api/canal/suggest` | GET | an open mod |
| `/api/edit/canals` | GET | an editable mod |
| `/api/edit/city_layout` | GET | an open mod |
| `/api/edit/damage` | GET | an editable mod |
| `/api/edit/hubs` | GET | an editable mod |
| `/api/edit/import_provinces_preview` | POST | an editable mod |
| `/api/edit/lanes` | GET | an editable mod |
| `/api/edit/people` | GET | an editable mod |
| `/api/edit/port` | GET | an editable mod |
| `/api/edit/road_suggest` | GET | an editable mod |
| `/api/edit/roads` | GET | an editable mod |
| `/api/edit/state_values` | GET | an editable mod |
| `/api/edit/traits` | GET | an editable mod |
| `/api/hygiene` | POST | an editable mod |
| `/api/slivers` | POST | an editable mod |
| `/api/splines/land` | GET | an open mod |
| `/api/terrains` | POST | an editable mod |
| `/api/trait_icon` | GET | an open mod |
