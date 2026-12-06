// The editor's page: each part sets itself up in the order the page has always started in.
import { setup as setup_core_dom } from "./core/dom.js";
import { setup as setup_app_dialog } from "./app/dialog.js";
import { setup as setup_app_open_mod } from "./app/open-mod.js";
import { setup as setup_map_load } from "./map/load.js";
import { setup as setup_view_compare } from "./view/compare.js";
import { setup as setup_map_view } from "./map/view.js";
import { setup as setup_panel_info } from "./panel/info.js";
import { setup as setup_view_search } from "./view/search.js";
import { setup as setup_view_lenses } from "./view/lenses.js";
import { setup as setup_view_terrain } from "./view/terrain.js";
import { setup as setup_view_straits } from "./view/straits.js";
import { setup as setup_features_pictures } from "./features/pictures.js";
import { setup as setup_view_routes_sea } from "./view/routes-sea.js";
import { setup as setup_view_routes_land } from "./view/routes-land.js";
import { setup as setup_edit_edit } from "./edit/edit.js";
import { setup as setup_edit_select } from "./edit/select.js";
import { setup as setup_edit_picks } from "./edit/picks.js";
import { setup as setup_edit_picker } from "./edit/picker.js";
import { setup as setup_edit_panel } from "./edit/panel.js";
import { setup as setup_edit_edits_tab } from "./edit/edits-tab.js";
import { setup as setup_features_states } from "./features/states.js";
import { setup as setup_features_shapes } from "./features/shapes.js";
import { setup as setup_features_terrain_paint } from "./features/terrain-paint.js";
import { setup as setup_features_subdivide } from "./features/subdivide.js";
import { setup as setup_features_slivers } from "./features/slivers.js";
import { setup as setup_features_straits_edit } from "./features/straits-edit.js";
import { setup as setup_features_state_details } from "./features/state-details.js";
import { setup as setup_features_people } from "./features/people.js";
import { setup as setup_features_port } from "./features/port.js";
import { setup as setup_features_war_damage } from "./features/war-damage.js";
import { setup as setup_features_canal_building } from "./features/canal-building.js";
import { setup as setup_features_water } from "./features/water.js";
import { setup as setup_features_canal_route } from "./features/canal-route.js";
import { setup as setup_features_roads } from "./features/roads.js";
import { setup as setup_features_hubs } from "./features/hubs.js";
import { setup as setup_features_traits } from "./features/traits.js";
import { setup as setup_app_guide } from "./app/guide.js";
import { setup as setup_app_settings } from "./app/settings.js";
import { setup as setup_app_modal } from "./app/modal.js";
import { S } from "./core/store.js";
import { showOpen } from "./app/open-mod.js";
import { loadProject } from "./map/load.js";
import { resize } from "./map/view.js";
import { applyUI } from "./app/guide.js";
import { getJSON } from "./core/api.js";
import { closeWin, openWin } from "./app/dialog.js";

setup_core_dom();
setup_app_dialog();
setup_app_open_mod();
setup_map_load();
setup_view_compare();
setup_map_view();
setup_panel_info();
setup_view_search();
setup_view_lenses();
setup_view_terrain();
setup_view_straits();
setup_features_pictures();
setup_view_routes_sea();
setup_view_routes_land();
setup_edit_edit();
setup_edit_select();
setup_edit_picks();
setup_edit_picker();
setup_edit_panel();
setup_edit_edits_tab();
setup_features_states();
setup_features_shapes();
setup_features_terrain_paint();
setup_features_subdivide();
setup_features_slivers();
setup_features_straits_edit();
setup_features_state_details();
setup_features_people();
setup_features_port();
setup_features_war_damage();
setup_features_canal_building();
setup_features_water();
setup_features_canal_route();
setup_features_roads();
setup_features_hubs();
setup_features_traits();
setup_app_guide();
setup_app_settings();
setup_app_modal();

// ---------- start ----------
// tell the server this tab is still open (it stops itself ~20 s after the last tab closes)

fetch("/api/ping"); setInterval(() => fetch("/api/ping").catch(() => {}), 5000);
window.addEventListener("pagehide", () => navigator.sendBeacon("/api/bye"));
document.addEventListener("visibilitychange", () => { if (!document.hidden) fetch("/api/ping").catch(() => {}); });
(async () => {
  resize();
  S.UI = Object.assign(S.UI, await getJSON("/api/ui").catch(() => ({})));
  applyUI();
  const open = showOpen(false);  // the "Open a mod" window, under the start screen
  if (S.UI.start_screen) openWin("startscreen");  // the mod loads behind it meanwhile
  const current = await open;
  if (current) { closeWin("overlay"); await loadProject(); }
})();
