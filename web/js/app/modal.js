import { $ } from "../core/dom.js";
import { closeWin, openWin } from "./dialog.js";
// ---------- pop-up for the team change list ----------
export function openModal(title, sub, text) {
  $("modaltitle").textContent = title; $("modalsub").textContent = sub; $("modaltext").value = text;
  $("copied").textContent = ""; openWin("modal");
}

// what this part of the page does when the page starts
export function setup() {
  $("modalclose").onclick = () => closeWin("modal");
  $("copybtn").onclick = async () => {
    try { await navigator.clipboard.writeText($("modaltext").value); }
    catch (e) { $("modaltext").select(); document.execCommand("copy"); }
    $("copied").textContent = "Copied. ";
  };
}
