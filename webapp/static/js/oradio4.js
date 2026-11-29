/*!
 * @package:      Oradio4
 * @author url:   https://oradiolabs.nl
 * @author email: info at oradiolabs dot nl
 * @copyright:    Stichting Oradio, All rights reserved.
 * @license:      GNU General Public License version 3; https://www.gnu.org/licenses/gpl-3.0.html
 */

/* ========== Helpers ========== */

// Keep alive: tell the Oradio the portal page is open and visible.
// The Oradio closes the portal a few minutes after the pings stop, so a user
// can switch to another app and come back, while a forgotten portal still
// closes by itself. Pings are only sent while the page is visible.
const KEEP_ALIVE_INTERVAL = 2000;	// ms

// Track if keep alive is active
let keepAliveStarted = false;

// Send one keep alive message if the page is visible
function sendKeepAlive()
{
	if (document.visibilityState !== "visible") return;
	fetch("/keep_alive", { method: "POST" }).catch(() => {});
}

// Single gatekeeper to start sending keep alive messages
function tryStart()
{
	// Debounce multiple starts
	if (keepAliveStarted) return;

	// Mark keep alive messaging started
	keepAliveStarted = true;

	// Announce the page right away, then keep pinging while visible
	sendKeepAlive();
	setInterval(sendKeepAlive, KEEP_ALIVE_INTERVAL);
}

// Lifecycle events (ALWAYS guarded)
document.addEventListener("DOMContentLoaded", tryStart);	// Important for iOS
window.addEventListener("focus", tryStart);					// Desktop/mobile

// Back from another app or tab: ping at once instead of waiting for the next tick
document.addEventListener("visibilitychange", () => { tryStart(); sendKeepAlive(); });
window.addEventListener("pageshow", () => { tryStart(); sendKeepAlive(); });	// iOS + BFCache

// User interaction fallback
["click", "touchstart", "keydown"].forEach(event =>
{
	document.addEventListener(
		event,
		tryStart,
		{
			once: true,		// Execute event once
			passive: true	// Don't use preventDefault: better responsiveness
		}
	);
});

// Android captive portal wraps the page in a native pull-to-refresh, which ignores CSS overscroll-behavior.
// It refreshes whenever the document is scrolled to the top. Keep the document scrolled by 1px, so a
// downward swipe in a scrollbox scrolls the scrollbox instead.
document.documentElement.style.minHeight = "calc(100% + 1px)";
function keepDocumentOffTop()
{
	if (window.scrollY < 1)
		window.scrollTo(0, 1);
}
window.addEventListener("load", keepDocumentOffTop);
window.addEventListener("resize", keepDocumentOffTop);
window.addEventListener("scroll", keepDocumentOffTop, { passive: true });

// Show waiting indicator
function showWaiting()
{
	document.getElementById('waiting').style.display = "block";
}

// Hide waiting indicator
function hideWaiting()
{
	document.getElementById('waiting').style.display = "none";
}

// Show notification
function showNotification(notification, message)
{
	notification.innerHTML = message;
	notification.style.display = "block";
}

// Hide notification
function hideNotification(notification)
{
	notification.style.display = "none";
}

// Log message on console and server
async function server_log(message)
{
	// Log on console
	console.log(message);

	// Log on server
	try
	{
		const cmd = "log_message";
		const args = { "message": message };

		// Submit log message to server
		await postJSON(cmd, args);
	}
	catch (err)
	{
		console.error(err);
	}

	// Hide waiting indicator
	hideWaiting();
}

// Close the web interface
function shutdownWebApp()
{
	// Remove header and navigation
	document.querySelectorAll("header, nav").forEach(el => el.remove());

	// Replace main content with message
	document.querySelector("main").innerHTML = 	"<div class=\"shuttingdown\">De web interface wordt afgesloten...</div>";

	// Fire-and-forget: server may terminate immediately
	postJSON("shutdown").catch(()=>{});
}

// Server access wrapper
async function postJSON(cmd, args = {})
{
	const retries = 2;		// Automatic retry
	const timeout = 5000;	// ms

	// Show waiting indicator
	showWaiting();

	// Retries
    for (let attempt = 0; attempt <= retries; attempt++)
	{
		try
		{
			// Timeout
			const controller = new AbortController();
			const id = setTimeout(() => controller.abort(), timeout);

			// Submit the request
			const response = await fetch("/execute",
			{
				method: "POST",
				headers: {"Content-Type": "application/json"},
				body: JSON.stringify({cmd, args}),
				signal: controller.signal
			});

			clearTimeout(id);

			// Throw for HTTP errors
			if (!response.ok)
			{
				// Mark no retry: the server answered -> a retry cannot change the outcome.
				const error = await response.json().catch(() => ({}));
				const httpError = new Error(error.message || `HTTP ${response.status}`);
				httpError.status = response.status;
				httpError.answered = true;
				throw httpError;
			}

			// Parse JSON safely
			const data = await response.json().catch(() => ({}));

			return data;
		}
		catch (err)
		{
			// Only transport failures are retried: a timeout, an aborted request or an
			// unreachable server can succeed on a second attempt, an answered request cannot.
			if (attempt < retries && !err.answered)
			{
				// Timeout -> retry
				console.warn(`Retrying /execute, attempt ${attempt+1}`, err);
				await new Promise(r => setTimeout(r, 500)); // short backoff
			}
			else if (err.answered)
			{
				// The server explained itself; do not bury that under a reachability hint.
				throw err;
			}
			else
			{
				throw new Error(`${err.message}. Controleer of de webapp actief is`);
			}
		}
	}
}

/* ========== Initialize Single Page Application (SPA) ========== */

// Global variables
let networks = [], networksPromise, networkInput, networkNotification, passwordBlock, passwordInput;	// Network
let playlistInput, playlistSongs, playlistNotification;													// Playlist songs
let customPlaylists, customList, customInput, customSongs, customNotification;							// Custom playlists
let searchInput, searchSongs, searchNotification;														// Search songs

// Execute when page HTML is loaded
document.addEventListener("DOMContentLoaded", () =>
{
// ===== Initialize: global =====

	// Buttons
	document.querySelector("img.shutdown-button").addEventListener("click", shutdownWebApp);

	// Navigation: Observe initial page
	observeActivePage();

// ===== Initialize: Network =====

	// Network page
	networkInput = document.getElementById("ssid-input");
	passwordBlock = document.getElementById("password-block");
	passwordInput = document.getElementById("password-input");
	const passwordIcon = document.getElementById("password-icon");
	networkNotification = document.getElementById("notification_network");
	// Buttons page
	playlistInput = document.getElementById("playlist-input"); 
	playlistSongs = document.getElementById("playlist-songs"); 
	playlistNotification = document.getElementById("notification_playlist");
	// Playlists page
	customInput = document.getElementById("custom-input");
	customList = document.getElementById("custom-list");
	customSongs = document.getElementById("custom-songs");
	customNotification = document.getElementById("notification_custom");
	searchInput = document.getElementById("search-input");
	searchSongs = document.getElementById("search-songs");
	searchNotification = document.getElementById("notification_search");

	// Buttons
	document.getElementById("submitCredentialsButton").addEventListener("click", submitCredentials);
	document.getElementById("addButton").addEventListener("click", () => addCustomPlaylist());
	document.getElementById("delButton").addEventListener("click", () => delCustomPlaylist());
	document.getElementById("submitSearchButton").addEventListener("click", submitSearch);

	// Show previous network if available
	const notificationOldSSID = document.getElementById("notification_oldssid");
	if (typeof oldssid !== "undefined" && oldssid && oldssid.length)
		showNotification(notificationOldSSID, `Oradio was verbonden met '${oldssid}'`);
	else
		showNotification(notificationOldSSID, "Oradio was niet verbonden met wifi");

	// When network input gets focus
	networkInput.addEventListener("focus", async () =>
	{
		// Clear Network notification
		hideNotification(networkNotification)
		
		// Get active networks
		networksPromise = getNetworks();

		// Populate dropdown with wifi networks broadcasing their SSID
		await populateNetworkDropdown();
	});

	// Clear Network notification when password input gets focus
	passwordInput.addEventListener("focus", () => hideNotification(networkNotification));

	// Password toggle
	passwordIcon.addEventListener("click", () =>
	{
		const isHidden = passwordInput.type === "password";
		passwordInput.type = isHidden ? "text" : "password";
		passwordIcon.classList.toggle("fa-eye", !isHidden);
		passwordIcon.classList.toggle("fa-eye-slash", isHidden);
	});

	// Populate the preset dropdowns with available directories and playlists
	populatePresetLists();

	// Clear notifications and hide songs scrollbox on focus
	playlistInput.addEventListener("focus", () =>
	{
		hideNotification(playlistNotification);
		hideScrollbox(playlistSongs);
	});

	// Get array with only the names of the playlists which are no webradio
	customPlaylists = playlists.filter(item => !item.webradio).map(item => item.playlist);

	// Track 
	function populateAutocompleteList()
	{
		// Hide notification and songs when selecting a new playlist
		hideNotification(customNotification);
		hideScrollbox(customSongs);

		// Get input for case insensitive matching
		const playlist = customInput.value.toLowerCase();

		// Show items matching input, empty shows all
		const matches = playlist.length
			? customPlaylists.filter(item => item.toLowerCase().includes(playlist))
			: customPlaylists;

		// Fill and show autocomplete list if it has entries, hide otherwise
		populateCustomDropdown(matches);

		// Do not show empty dropdown
		if (matches.length > 0)
			showScrollbox(customList, customInput);
		else
			hideScrollbox(customList);

		// Show/hide save buttons
		updateAddButtons();
	}

	// Update list when clicked or while typing
	customInput.addEventListener("focus", (event) => populateAutocompleteList());
	customInput.addEventListener("input", (event) => populateAutocompleteList());

	// Show/hide add and del buttons
	customInput.addEventListener("inputValueChanged", () => updateAddButtons());
	customSongs.addEventListener("scrollboxPopulated", () => updateDelButtons());

	// Clear notifications and hide search songs scrollbox on focus
	searchInput.addEventListener("focus", () =>
	{
		hideNotification(searchNotification);
		hideScrollbox(searchSongs);
	});
});

/* ========== Navigation ========== */

// Switch active page
document.querySelectorAll("nav button").forEach(button =>
{
	button.addEventListener("click", () =>
	{
		// Get new target page
		const page = document.getElementById(button.dataset.page);

		// Only switch if page exists and is not already active
		if (!page || page.classList.contains("active"))
			return; // Do nothing if same page

		// Hide waiting indicator
		hideWaiting();

		// Hide all pages
		document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));

		// Hide notifications, except persistent
		document.querySelectorAll(".notification:not(.persistent)").forEach(element => { element.style.display = "none"; });

		// Show new active page
		page.classList.add("active");
		if (page.id === "music-cards")
			loadMusicCards();

		// Observe new active page
		observeActivePage();

		// Reset scroll to top
		page.scrollTop = 0;
	});
});

/* ========== Fit content to screen ========== */

// MutationObserver to track content changes
const contentObserver = new MutationObserver((mutationsList) =>
{
	// We only care about the active page
	const activePage = document.querySelector(".page.active");
	if (activePage)
		updatePageScrollState(activePage);
});

// Start observing active page
function observeActivePage()
{
	// Unobserve previous pages
	contentObserver.disconnect();

	const activePage = document.querySelector(".page.active");
	if (activePage)
	{
		// Observe child additions/deletions en style en class attribute changes anywhere in the page
		contentObserver.observe(
			activePage,
			{
				childList: true,
				subtree: true,
				attributes: true,
				attributeFilter: ["style", "class"]
			}
		);

		// Initial check
		updatePageScrollState(activePage);
	}
}

// Get bottom position of last visible element on page
function getPageBottom()
{
	// Get active page
	const page = document.querySelector(".page.active");

	// Initialize
	let maxBottom = 0;

	// Iterate over elements on page
	page.querySelectorAll(":scope > *").forEach(el =>
	{
		// Ignor hidden elements
		const style = getComputedStyle(el);
		if (style.display === "none" || style.visibility === "hidden") return;

		// Get bottom position
		const bottom = el.getBoundingClientRect().bottom + window.scrollY;

		// Keep last position
		maxBottom = Math.max(maxBottom, bottom);
	});

	// Return vertical position of bottom of last visible element
	return maxBottom;
}

// Check if page needs scrolling
function updatePageScrollState(page)
{
	// Get the safe bottom vertical position
	const safeBottom =	parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--safe-bottom"));

	// Get the vertical position of the last visible element on the page
	const lastBottom = getPageBottom();

	// Get the navigation heights with and without images
	const navHeightWithImages =	parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--nav-height-max"));
	const navHeightWithoutImages =	parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--nav-height-min"));

	// Get the vertical position of the navigation bar including images
	const navTop = document.documentElement.scrollHeight - safeBottom - navHeightWithImages;

	// Tweak the scroll threshold and navigation menu images for optimal screen usage
	if (navTop > lastBottom)
	{
		// Set scroll threshold to navigation with images
		document.documentElement.style.setProperty("--navigation-height", (safeBottom + navHeightWithImages) + "px");

		// Navigation images fit, so show them
		document.querySelectorAll("nav button span").forEach(img => img.style.display = "block");
	}
	else
	{
		// Set scroll threshold to navigation without images
		document.documentElement.style.setProperty("--navigation-height", (safeBottom + navHeightWithoutImages) + "px");

		// Navigation images do not fit, so hide them
		document.querySelectorAll("nav button span").forEach(img => img.style.display = "none");
	}
}

// Refresh after window resize or rotation
function refreshLayout()
{
	// Allow transition to finish before doing own stuff
	setTimeout(() => { observeActivePage();	}, 100);
}
window.addEventListener("resize", refreshLayout);				// Android & Desktop
window.addEventListener("orientationchange", refreshLayout);	// Apple

/* ========== Scrollbox ========== */

// Create scrollbox row
function createRow(option)
{
	// Create the outer div
	const row = document.createElement("div");
	row.className = "scrollbox-row";

	// Create the inner div
	const rowText = document.createElement("div");
	rowText.className = "scrollbox-row-text";

	// Add the text
	rowText.textContent = option;

	// Put the inner div inside the outer div
	row.appendChild(rowText);

	return row;
}

// Show scrollbox, selecting row matching input value
function showScrollbox(scrollbox, input)
{
	// Get text from given input
	const inputText = input.value.trim();

	// Get rows inside the given scrollbox
	const rows = scrollbox.querySelectorAll(".scrollbox-row");

	// Highlight row matching input
	rows.forEach(row =>
	{
		const rowText = row.querySelector(".scrollbox-row-text").textContent.trim() || "";
		if (rowText === inputText)
			row.classList.add("selected");
		else
			row.classList.remove("selected");
	});

	// Show scrollbox
	scrollbox.style.display = "block";
}

// Hide scrollbox (added for maintainability)
function hideScrollbox(scrollbox)
{
	scrollbox.style.display = "none";
}

/* ========== Dropdown ========== */

document.addEventListener("click", (event) =>
{
	const target = event.target;

	// First: Icon click (only if the clicked element or its ancestor is an icon)
	const icon = target.closest(".icon-button");
	if (icon)
	{
		const row = icon.closest(".scrollbox-row");
		handleIconClick(row);
		event.stopPropagation(); // prevent row click handler
		return;
	}

	// Second: Row click (only if clicked inside a row but NOT on an icon)
	const row = target.closest(".scrollbox-row");
	if (row)
	{
		handleRowClick(row);
		event.stopPropagation(); // prevent custom select click handler
		return;
	}

	// Third: Click inside custom-select
	const select = target.closest(".custom-select");
	if (select)
	{
		handleSelectClick(target, select);
		return;
	}

	// Clicked outside any custom-select: close all
	closeDropdowns();
});

// Select row and trigger CALLBACK handler
function handleIconClick(row)
{
	// Only modify icons in a row
	if (row)
	{
		// Highlight selected row
		row.parentElement.querySelectorAll(".scrollbox-row").forEach(r => r.classList.remove("selected"));
		row.classList.add("selected");

		// Save/remove song from playlist
		if (row.querySelector(".delete-button-small"))
			delSongFromPlaylist(row);
		else if (row.querySelector(".save-button-small"))
			addSongFromPlaylist(row);
		else
			console.error("Undefined modify request for row:", row);
	}
}

// Select row and trigger CALLBACK handler
function handleRowClick(row)
{
	// Get closest scrollbox, input and icon elements
	const scrollbox = row.closest(".scrollbox");
	const select = row.closest(".custom-select");
	const input = select.querySelector("input");
	const icon = select.querySelector(".custom-icon");

	if (input)
	{
		// Set input value with sanitized row text
		input.value = row.querySelector(".scrollbox-row-text").textContent.trim();

		// Dispatch a custom input value changed event
		input.dispatchEvent(new Event("inputValueChanged", { bubbles: true }));

		// Hide scrollbox
		hideScrollbox(scrollbox);
	}

	if (icon)
		// Rotate icon to "closed"
		icon.classList.remove("open");

	// Highlight selected row
	scrollbox.querySelectorAll(".scrollbox-row").forEach(r => r.classList.remove("selected"));
	row.classList.add("selected");

	// CALLBACK: pass row for follow-up actions
	onRowSelect(select.dataset.action, row, select.dataset.notification);
}

// Open dropdown scrollbox on input or icon click
function handleSelectClick(target, select)
{
	// Get closest input, icon and scrollbox elements
	const input = select.querySelector("input");
	const icon = select.querySelector(".custom-icon");
	const dropdown = select.querySelector(".scrollbox.dropdown");

	// Click on input or dropdown icon
	if (target === input || target === icon)
	{
		// Close any open dropdown scrollboxes
		closeDropdowns();

		// Show the dropdown scrollbox
		showScrollbox(dropdown, input)

		if (icon)
			// Rotate icon to "open"
			icon.classList.add("open");

		// Reset scrollbox to top
		dropdown.scrollTop = 0;
	}
}

// Close dropdown scrollboxes
function closeDropdowns()
{
	document.querySelectorAll(".custom-select .scrollbox.dropdown").forEach(scrollbox =>
	{
		// If open, close dropdown scrollbox
		if (getComputedStyle(scrollbox).display !== "none")
			hideScrollbox(scrollbox);

		// If present, rotate icon to "closed"
		const icon = scrollbox.closest(".custom-select")?.querySelector(".custom-icon");
		if (icon) icon.classList.remove("open");
	});
}

/* ========== CALLBACK ========== */

// CALLBACK: action for selected row
function onRowSelect(action, row, notification)
{
	switch (action)
	{
		case "network":
			// Get network ssid
			const ssid = row.querySelector(".scrollbox-row-text").textContent.trim();
			// Show password input only if network requires it
			showPassword(ssid);
			break;

		case "playlist-input":
			// Get input
			const input = document.getElementById(row.dataset.input);
			// Get scrollbox
			const scrollbox = document.getElementById(row.dataset.target);
			// Get playlist
			var playlist = row.querySelector(".scrollbox-row-text").textContent.trim();
			// Show scrollbox with custom playlist songs
			showSongs(input, scrollbox, playlist, notification);
			break;

		case "play":
			// Get filename of song to play
			const songfile = row.dataset.songfile;
			// Get song description
			const songtext = row.querySelector(".scrollbox-row-text").textContent.trim();
			// Play selected song
			playSong(notification, songfile, songtext);
			break;

		default:
			console.error("Unexpected action for row:", row);
	}
}

/* ========== Network page - Network ========== */

// Fetch networks from server
async function getNetworks()
{
	const errorMessage = "Ophalen van de actieve wifi netwerken is mislukt";

	try
	{
		const cmd = "networks";
		const networks = (await postJSON(cmd)) || [];
		if (networks.length === 0)
		{
			showNotification(networkNotification, `<span class="warning">No wifi networks found</span>`);
			return [];
		}

		// Sort alphabetically
		return networks.sort((a, b) =>
			a.ssid.localeCompare(b.ssid, undefined, { sensitivity: "base" })
		);
	}
	catch (err)
	{
		showNotification(networkNotification, `<span class="error">${errorMessage}<br>${err.message || "Onbekende fout"}</span>`);
		console.error(err);
	}
	// Avoid undefined
	return [];
}

// Populate dropdown with networks
async function populateNetworkDropdown()
{
	// Wait for active wifi networks
	const networks = await networksPromise;

	// Populate dropdown with wifi network id's
	const dropdown = document.querySelector(".network.custom-select .scrollbox.dropdown");
	const fragment = document.createDocumentFragment();
	networks.forEach(network =>
	{
		const row = createRow(network.ssid);
		fragment.appendChild(row);
	});
	dropdown.replaceChildren(fragment);

	// Hide waiting indicator
	hideWaiting();
}

// CALLBACK entry point: Show/hide password input based on network type
async function showPassword(ssid)
{
	passwordInput.value = "";
	const networks = await networksPromise;
	const network = networks.find(n => n.ssid === ssid);
	passwordBlock.style.display = (!network || network.type === "closed") ? "block" : "none";
}

// Submit network credentials
async function submitCredentials()
{
	hideNotification(networkNotification);

	const ssid = networkInput.value;
	if (!ssid)
	{
		showNotification(networkNotification, `<span class="error">Kies een wifi netwerk</span>`);
		return;
	}

	const pswd = passwordInput.value;
	const ignorePassword = window.getComputedStyle(passwordBlock).display === "none";
	if (!ignorePassword && pswd.length < 8)
	{
		showNotification(networkNotification, `<span class="error">Wachtwoord moet minimaal 8 karakters zijn</span>`);
		return;
	}

	const errorMessage = `Verbinding maken met netwerk '${ssid}' is mislukt`;

	try
	{
		const cmd = "connect";
		const args = { "ssid": ssid, "pswd": pswd };

		// Submit credentials to server
		await postJSON(cmd, args);

		showNotification(networkNotification,`De webapp wordt afgesloten<br>Oradio probeert te verbinden met '${ssid}'`);
	}
	catch (err)
	{
		showNotification(networkNotification, `<span class="error">${errorMessage}<br>${err.message || "Onbekende fout"}</span>`);
		console.error(err);
	}
}

/* ========== Buttons page - Presets ========== */

// Convert directories and playlists into scrollbox rows
function populatePresetLists()
{
	// Get alphabetically sorted array with directories and playlist names
	const playlistNames = playlists.map(item => item.playlist);
	let options = directories.concat(playlistNames);
	options.sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));

	// Create dropdown lists with options and actions
	document.querySelectorAll(".presets").forEach(container =>
	{
		const dropdown = container.querySelector(".scrollbox.dropdown");

		const fragment = document.createDocumentFragment();
		options.forEach(option =>
		{
			const row = createRow(option);
			row.dataset.input = playlistInput.id;
			row.dataset.target = playlistSongs.id;
			fragment.appendChild(row);
		});
		dropdown.replaceChildren(fragment);
	});
}

let selectedPreset = "preset1";
let addingPresetSource = false;

function presetOptions()
{
	const sources = directories.map(ref => ({type: "directory", ref}));
	for (const item of playlists)
		sources.push({type: item.webradio ? "radio" : "playlist", ref: item.playlist});
	return sources.sort((a, b) => a.ref.localeCompare(b.ref, "nl"));
}

function presetSources(options)
{
	const value = presetAssignments[selectedPreset];
	if (typeof value !== "string")
		return value?.sources ?? [];
	if (!value)
		return [];
	// Legacy names resolve stored playlists before directories in MPD.
	return [options.find(source => source.ref === value && source.type !== "directory") ??
		{type: "directory", ref: value}];
}

function renderPresetSources()
{
	const options = presetOptions();
	const saved = presetSources(options);
	const rows = document.getElementById("preset-sources");
	const sources = addingPresetSource ? [...saved, null] : saved;
	for (const button of document.querySelectorAll("#preset-keys button"))
		button.setAttribute("aria-pressed", String(button.dataset.preset === selectedPreset));
	document.getElementById("preset-heading").textContent =
		`Bronnen voor toets ${selectedPreset.at(-1)}`;
	rows.replaceChildren();

	const icons = {directory: "fa-folder", playlist: "fa-rectangle-list", radio: "fa-circle-play"};
	const types = {directory: "Map", playlist: "Speellijst", radio: "Radio"};
	for (const [index, source] of sources.entries())
	{
		const row = document.createElement("div");
		row.className = "music-card-source";
		const picker = document.createElement("div");
		picker.className = "music-card-source-picker";
		const icon = document.createElement("i");
		icon.className = `fa-regular ${icons[source?.type] ?? "fa-folder"}`;
		icon.hidden = !source;
		icon.setAttribute("aria-hidden", "true");

		const select = document.createElement("select");
		select.setAttribute("aria-label", `Bron ${index + 1}${source ? ", " + types[source.type] : ""}`);
		const placeholder = new Option("Kies een bron", "");
		placeholder.disabled = true;
		select.add(placeholder);
		const current = source ? musicCardSourceKey(source) : "";
		const choices = new Map(options
			.filter(option => option.type !== "radio" || sources.length === 1)
			.map(option => [musicCardSourceKey(option), option]));
		const missing = source && !choices.has(current);
		if (missing)
			choices.set(current, source);
		for (const [key, option] of choices)
		{
			const sameName = options.some(other => other.ref === option.ref && other.type !== option.type);
			const label = option.ref + (sameName ? ` (${types[option.type]})` : "") +
				(missing && key === current ? " · Ontbreekt" : "");
			const item = new Option(label, key);
			item.disabled = key !== current && saved.some(other => musicCardSourceKey(other) === key);
			select.add(item);
		}
		select.value = current;
		select.addEventListener("change", () =>
		{
			const next = [...sources];
			next[index] = choices.get(select.value);
			savePresetSources(next, () => rows.children[index]?.querySelector("select"));
		});

		const remove = document.createElement("button");
		remove.type = "button";
		remove.className = "icon-button delete-button-large";
		remove.title = "Bron verwijderen";
		remove.setAttribute("aria-label", `Bron ${index + 1} verwijderen`);
		remove.addEventListener("click", () =>
		{
			const focus = () => rows.children[Math.min(index, rows.children.length - 1)]
				?.querySelector("button") ?? document.getElementById("preset-add");
			if (source)
				savePresetSources(saved.filter((_source, position) => position !== index), focus);
			else
			{
				addingPresetSource = false;
				renderPresetSources();
				focus().focus();
			}
		});
		picker.append(icon, select);
		row.append(picker, remove);
		rows.append(row);
	}

	const limit = document.getElementById("preset-limit");
	const radio = saved.some(source => source.type === "radio");
	const full = saved.length >= presetMaxSources;
	limit.textContent = full ? `Maximaal ${presetMaxSources} bronnen` :
		radio ? "Eén radiozender per toets" : "";
	document.getElementById("preset-add").disabled = full || radio || addingPresetSource ||
		!options.some(option => (option.type !== "radio" || !saved.length) &&
			!saved.some(source => musicCardSourceKey(option) === musicCardSourceKey(source)));
}

async function savePresetSources(sources, focus)
{
	const form = document.getElementById("preset-form");
	const message = document.getElementById("preset-message");
	const preset = selectedPreset;
	form.disabled = true;
	message.className = "";
	message.textContent = "Opslaan…";
	try
	{
		presetAssignments[preset] = await postJSON("save_preset_sources", {
			preset, sources, mount: presetMount, previous: presetAssignments[preset],
		});
		message.className = "music-card-saved";
		message.textContent = "✓ Opgeslagen";
	}
	catch (error)
	{
		message.className = "error";
		message.textContent = error.message || "Opslaan mislukt";
	}
	finally
	{
		hideWaiting();
		form.disabled = false;
		addingPresetSource = false;
		renderPresetSources();
		focus()?.focus();
	}
}

document.addEventListener("DOMContentLoaded", () =>
{
	const form = document.getElementById("preset-form");
	for (const button of document.querySelectorAll("#preset-keys button"))
		button.addEventListener("click", () =>
		{
			if (selectedPreset === button.dataset.preset)
				return;
			selectedPreset = button.dataset.preset;
			addingPresetSource = false;
			document.getElementById("preset-message").textContent = "";
			renderPresetSources();
		});
	document.getElementById("preset-add").addEventListener("click", () =>
	{
		addingPresetSource = true;
		document.getElementById("preset-message").textContent = "";
		renderPresetSources();
		document.querySelector("#preset-sources > :last-child select").focus();
	});
	renderPresetSources();
	if (presetMount === null)
	{
		form.disabled = true;
		document.getElementById("preset-message").textContent = "Plaats de USB-stick en vernieuw de pagina.";
	}
});

/* ========== Buttons page - playlist songs & Playlists page - search songs ========== */

// CALLBACK entry point: Show playlist songs in scrollbox
async function showSongs(input, scrollbox, playlist, notification)
{
	// Show scrollbox with playlist songs, hide if empty
	const songs = await getPlaylistSongs(playlist);
	if (songs.length)
		populateSongsScrollbox(input, scrollbox, songs, notification);
	else
		hideScrollbox(scrollbox);

	// Hide waiting indicator
	hideWaiting();
}

// Get the songs for the given playlist
async function getPlaylistSongs(playlist)
{
	// Clear notification
	hideNotification(playlistNotification);

	// Set error template
	const errorMessage = `Ophalen van de liedjes van speellijst '${playlist}' is mislukt`;

	try
	{
		const cmd = "playlist";
		const args = { "playlist": playlist };

		// Wait for songs to be returned by the server
		const songs = (await postJSON(cmd, args)) || [];

		// Warn if no songs found
		if (songs.length === 0)
		{
			// Inform user playlist is empty
			showNotification(playlistNotification, `<span class="warning">Speellijst '${playlist}' is leeg</span>`);

			// Failed to fetch songs
			return [];
		}

		// Check if playlist is web radio
		if ((/^https?:/.test(songs[0]["file"])))
		{
			// Inform user playlist is webradio
			showNotification(playlistNotification, `<span class="warning">Speellijst '${playlist}' is webradio</span>`);

			// Failed to fetch songs
			return [];
		}

		// Return playlist songs
		return songs;
	}
	catch (err)
	{
		showNotification(playlistNotification, `<span class="error">${errorMessage}<br>${err.message || "Onbekende fout"}</span>`);
		console.error(err);
	}
	// Avoid Undefined
	return [];
}

// Convert songs into scrollbox rows
function populateSongsScrollbox(input, scrollbox, songs, notification)
{
	// Create fragment
	const fragment = document.createDocumentFragment();

	// Populate fragment
	songs.forEach(song =>
	{
		const row = createRow(`${song.artist} - ${song.title}`);
		row.dataset.songfile = song.file;
		fragment.appendChild(row);
	});

	// Replace old rows efficiently
	scrollbox.replaceChildren(fragment);

	// Show the scrollbox if input exists
	if (input)
		showScrollbox(scrollbox, input);

	// Reset scrollbox to top
	scrollbox.scrollTop = 0;

	// Dispatch a custom scrollbox populated event
	scrollbox.dispatchEvent(new Event("scrollboxPopulated", { bubbles: true }));
}

// Submit the song to the server for playback
async function playSong(notification, songfile, songtitle)
{
	const notify = document.getElementById(notification);
	if (!notify)
	{
		console.warn(`playSong(): notification element '${notification}' not found`);
		return;
	}

	hideNotification(notify);

	const errorMessage = `Er is een fout opgetreden bij het indienen van het te spelen liedje '${songtitle}'`;

	try
	{
		const cmd = "play";
		const args = { "song": songfile };
		await postJSON(cmd, args);
	}
	catch (err)
	{
		showNotification(notify, `<span class="error">${errorMessage}<br>${err.message || "Onbekende fout"}</span>`);
		console.error(err);
	}

	// Hide waiting indicator
	hideWaiting();
}

/* ========== Playlist page - custom ========== */

// Add/remove save buttons to add songs to playlist
function updateAddButtons()
{
	const playlist = customInput.value.trim();
	const existsInCustom = customPlaylists.some(n => n.toLowerCase() === playlist.toLowerCase());

	// Add save buttons to each row
	const rows = document.querySelectorAll("#search-songs .scrollbox-row");

	rows.forEach((row, index) =>
	{
        const existingButton = row.querySelector(".save-button-small");

		if (playlist && existsInCustom)
		{
			// Add if missing
			if (!existingButton)
			{
				const icon = document.createElement("span");
				icon.className = "icon-button save-button-small";
				row.appendChild(icon);
			}
		}
		else
		{
            // Remove if it exists
            if (existingButton)
                existingButton.remove();
		}
	});

	// Custom playlists may have been added
	populatePresetLists();
	renderPresetSources();
}

// Add delete buttons to remove songs from playlist
function updateDelButtons()
{
	// Add remove buttons to each row
	const rows = document.querySelectorAll("#custom-songs .scrollbox-row");

	rows.forEach((row, index) =>
	{
		// Add if missing
		if (!row.querySelector(".delete-button-small"))
		{
			const icon = document.createElement("span");
			icon.className = "icon-button delete-button-small";
			row.appendChild(icon);
		}
	});

	// Custom playlists may have been removed
	populatePresetLists();
	renderPresetSources();
}

// Populate dropdown with custom playlists
async function populateCustomDropdown(playlists)
{
	// Add playlists to dropdown
	const fragment = document.createDocumentFragment();
	playlists.forEach(playlist =>
	{
		const row = createRow(playlist);
		row.dataset.input = customInput.id;
		row.dataset.target = customSongs.id;
		fragment.appendChild(row);
	});
	customList.replaceChildren(fragment);
}

// Create custom playlist if it does not exist
async function addCustomPlaylist()
{
	// Hide notification, autocomplete list and songs when adding a new playlist
	hideNotification(customNotification);
	hideScrollbox(customSongs);
	hideScrollbox(customList);

	// Get input value or empty string
	const playlist = customInput.value.trim() || "";

	const existsInCustom = playlists.some(n => n["playlist"].toLowerCase() === playlist.toLowerCase());
	const existsInDirectory = directories.some(n => n.toLowerCase() === playlist.toLowerCase());

	// Warn if empty or exists, as custom playlist or directory
	if (!playlist || existsInCustom || existsInDirectory)
	{
		showNotification(customNotification, `<span class="warning">De naam '${playlist}' is bezet.<br>Kies een andere speellijstnaam</span>`);
		return;
	}

	// Set error template
	const errorMessage = `Opslaan van speellijst '${playlist}' mislukt`;

	// Add playlist on server
	if (await modifyPlaylist("Add", playlist, null, errorMessage))
		// new playlist is empty, so also clear the songs
		customSongs.innerHTML = "";

	// Inform user
	showNotification(customNotification, `<span class="success">Speellijst '${playlist}' is toegevoegd<br>Zoek liedjes en voeg toe met de <span class="icon-button save-button-tiny"></span>-knop</span>`);

	// Show/hide save buttons
	updateAddButtons();
}

// Remove custom playlist if it exists
async function delCustomPlaylist()
{
	// Hide notification, autocomplete list and songs when removing a playlist
	hideNotification(customNotification);
	hideScrollbox(customSongs);
	hideScrollbox(customList);

	// Get input value or empty string
	const playlist = customInput.value.trim() || "";

	const existsInCustom = customPlaylists.some(n => n.toLowerCase() === playlist.toLowerCase());
	const existsInDirectory = directories.some(n => n.toLowerCase() === playlist.toLowerCase());

	// Warn if empty or not exists or is a directory
	if (!playlist || !existsInCustom || existsInDirectory)
	{
		showNotification(customNotification, `<span class="warning">Kies of typ een <em>bestaande</em> speellijstnaam</span>`);
		return;
	}

	// Typed directory references do not point at stored playlists.
	const inUse = Object.values(presetAssignments).some(value => value === playlist ||
		value?.sources?.some(source => source.type === "playlist" && source.ref === playlist));
	if (inUse)
	{
		showNotification(customNotification, `<span class="warning"> Speellijst '${playlist}' niet verwijderd, want gekoppeld aan voorkeursknop(pen)</span>`);
		return;
	}

	// Set error template
	const errorMessage = `Verwijderen van speellijst '${playlist}' mislukt`;

	// Remove (song from) playlist from server
	if (await modifyPlaylist("Remove", playlist, null, errorMessage))
		// playlist is gone, so also clear the songs
		customSongs.innerHTML = "";

	// Clear custom playlist input
	customInput.value = "";

	// Inform user
	showNotification(customNotification, `<span class="success">Speellijst '${playlist}' is verwijderd</span>`);

	// Show/hide save buttons
	updateAddButtons();

	// Clear the playlist viewer when its list is deleted
	if (playlist === playlistInput.value.trim())
	{
		playlistInput.value = "";
		hideScrollbox(playlistSongs);
	}
}

// CALLBACK entry point: Add song to playlist
async function addSongFromPlaylist(row)
{
	hideNotification(customNotification);

	// Get songfile to add
	const songfile = row.dataset.songfile;

	// Get playlist to add song to
	const playlist = customInput.value.trim();

	// Set error template
	const errorMessage = `Toevoegen van '${songfile}' aan speellijst '${playlist}' mislukt`;

	// Add (song to) playlist from server
	if (await modifyPlaylist("Add", playlist, songfile, errorMessage))
	{
		// Also add song to scrollbox - faster than reloading
		const copy = row.cloneNode(true);	// true = deep clone (includes children)
		const icon = copy.querySelector(".save-button-small");
		icon.classList.remove("save-button-small");
		icon.classList.add("delete-button-small");
		customSongs.appendChild(copy);
	}

	// Cleanup
	showScrollbox(customSongs, customInput);
}

// CALLBACK entry point: Remove song from playlist
async function delSongFromPlaylist(row)
{
	hideNotification(customNotification);

	// Get songfile to remove
	const songfile = row.dataset.songfile;

	// Get playlist to remove song from
	const playlist = customInput.value.trim();

	// Set error template
	const errorMessage = `Verwijderen van '${songfile}' uit speellijst '${playlist}' mislukt`;

	// Remove (song to) playlist from server
    if (await modifyPlaylist("Remove", playlist, songfile, errorMessage))
		// Also remove song from scrollbox - faster than reloading
		row.remove();

	// Cleanup
	showScrollbox(customSongs, customInput);
}

// Send playlist and song to server
async function modifyPlaylist(action, playlist, songfile, errorMessage)
{
	try
	{
		const cmd = "modify";
		const args = { "action": action, "playlist": playlist, "song": songfile };
		playlists = (await postJSON(cmd, args)) || [];
		customPlaylists = playlists.filter(item => !item.webradio).map(item => item.playlist);
		return true;
	}
	catch (err)
	{
		showNotification(customNotification, `<span class="error">${errorMessage}<br>${err.message || "Onbekende fout"}</span>`);
		console.error(err);
		return false;
	}
	finally
	{
		// Hide waiting indicator
		hideWaiting();
	}
}

/* ========== Playlist page - Search ========== */

// Show search results in scrollbox
async function submitSearch()
{
	hideNotification(searchNotification);

	// Get search input
	const pattern = searchInput.value.trim();

	// Check for minimal search pattern length
	if (pattern.length < 3)
	{
		showNotification(searchNotification, `<span class="warning">Typ zoekopdracht met minstens 3 tekens</span>`);
		return;
	}

	// Get songs from server
	const songs = await getSearchSongs(pattern);
	if (songs.length)
		populateSongsScrollbox(searchInput, searchSongs, songs, searchNotification);

	// Show/hide save buttons
	updateAddButtons();

	// Hide waiting indicator
	hideWaiting();
}

// Function to get the songs for the given search pattern
async function getSearchSongs(pattern)
{
	// Set error template
	const errorMessage = `Ophalen van de liedjes voor '${pattern}' is mislukt`;

	try
	{
		const cmd = "search";
		const args = { "pattern": pattern };

		// Wait for songs to be returned by the server
		const songs = (await postJSON(cmd, args)) || [];

		// Warn if no songs found
		if (songs.length === 0)
		{
			// Inform user playlist is empty
			showNotification(searchNotification, `<span class="warning">Geen liedjes gevonden met '${pattern}' in de naam van de artiest of in de titel<br>Gebruik een andere zoekopdracht</span>`);

			// Failed to fetch songs
			return [];
		}

		// Return songs matching search pattern
		return songs;
	}
	catch (err)
	{
		showNotification(searchNotification, `<span class="error">${errorMessage}<br>${err.message || "Onbekende fout"}</span>`);
		console.error(err);
	}
	return [];
}

/* ========== Status page ========== */

// Prevent auto-detect linking datetime strings
document.addEventListener("DOMContentLoaded", () =>
{
	const zeroWidth = "\u200B"; // zero-width space

	// Select all table cells (adjust selector if needed)
	document.querySelectorAll("td").forEach(td =>
	{
		// Only process if it has text content
		if (td.textContent.trim().length > 0)
		{
			// Insert zero-width space before every digit
			td.innerHTML = td.textContent.replace(/(\d)/g, zeroWidth + "$1");
		}
	});
});

/* ========== Music cards ========== */

let musicCardSettings, musicCardView;
let musicCardDraft = [];
let musicCardBusy = false;

function musicCardElement(name)
{
	return document.getElementById("music-card-" + name);
}

function musicCardSourceKey(source)
{
	return JSON.stringify([source.type, source.ref]);
}

const musicCardSourceTypes = {
	directory: {name: "Muziekmap", icon: "fa-folder"},
	playlist: {name: "Afspeellijst", icon: "fa-rectangle-list"},
};

function renderMusicCardSources()
{
	const rows = musicCardElement("sources");
	rows.replaceChildren();
	const ready = musicCardView?.ready;
	const cardSelected = Boolean(musicCardElement("select").value);
	musicCardElement("sources-heading").hidden = !cardSelected;
	musicCardElement("add").hidden = !cardSelected;
	if (musicCardView && !ready)
		musicCardElement("reload").hidden = false;
	const statuses = {missing: "Ontbreekt", empty: "Leeg", unknown: "Status onbekend"};
	const options = musicCardView?.options ?? [];

	for (const [index, source] of musicCardDraft.entries())
	{
		const row = document.createElement("div");
		row.className = "music-card-source";
		const select = document.createElement("select");
		const type = source && musicCardSourceTypes[source.type];
		select.setAttribute("aria-label", type ? `Bron ${index + 1}, ${type.name}` : `Bron ${index + 1}`);
		const current = source ? musicCardSourceKey(source) : "";
		const placeholder = new Option("Kies een muziekbron", "");
		placeholder.disabled = true;
		select.add(placeholder);
		const choices = new Map(options.map(option => [musicCardSourceKey(option), option]));
		if (source)
			choices.set(current, source);
		for (const [key, option] of choices)
		{
			const status = key === current ? statuses[option.status] : "";
			const optionType = musicCardSourceTypes[option.type];
			const sameName = choices.has(musicCardSourceKey({
				type: option.type === "directory" ? "playlist" : "directory",
				ref: option.ref,
			}));
			const label = option.ref + (status ? ` · ${status}` : "");
			const suffix = sameName ? ` (${optionType.name})` : "";
			const item = new Option(label + suffix, key);
			item.setAttribute("aria-label", `${optionType.name}: ${label}`);
			item.disabled = key !== current && musicCardDraft.some(
				other => other && musicCardSourceKey(other) === key);
			select.add(item);
		}
		select.value = current;
		select.disabled = !ready;
		select.addEventListener("change", () =>
		{
			const chosen = choices.get(select.value);
			if (chosen && select.value !== current)
			{
				const sources = [...musicCardDraft];
				sources[index] = chosen;
				saveMusicCardSources(sources, () => rows.children[index]?.querySelector("select"));
			}
		});

		const remove = document.createElement("button");
		remove.type = "button";
		remove.className = "icon-button delete-button-large";
		remove.title = "Bron verwijderen";
		remove.disabled = !ready;
		remove.setAttribute("aria-label", `Bron ${index + 1} verwijderen`);
		remove.addEventListener("click", () =>
		{
			const sources = musicCardDraft.filter((_source, position) => position !== index);
			const focus = () => rows.children[Math.min(index, rows.children.length - 1)]
				?.querySelector("button") || musicCardElement("add");
			if (source)
				saveMusicCardSources(sources, focus);
			else
			{
				musicCardDraft = sources;
				renderMusicCardSources();
				focus().focus();
			}
		});
		const icon = document.createElement("i");
		icon.className = type ? `fa-regular ${type.icon}` : "";
		icon.hidden = !type;
		icon.setAttribute("aria-hidden", "true");

		// Show the source icon beside the name in the closed picker.
		const label = document.createElement("span");
		label.className = "music-card-source-name";
		label.setAttribute("aria-hidden", "true");
		const status = source && statuses[source.status];
		label.textContent = source ? source.ref + (status ? ` · ${status}` : "") : placeholder.text;
		const picker = document.createElement("div");
		picker.className = "music-card-source-picker";
		picker.append(icon, label, select);
		row.append(picker, remove);
		rows.append(row);
	}

	musicCardElement("summary").textContent = !musicCardView ? "" : !ready ?
		"Bronnen kunnen tijdelijk niet worden gecontroleerd." :
		musicCardView.legacy ? "Bestaande koppeling. Een wijziging wordt direct opgeslagen." :
		musicCardDraft.length === 0 ? "Nog in te stellen" : "";
	const limit = musicCardSettings?.max_sources;
	const limitReached = musicCardDraft.filter(Boolean).length >= limit;
	musicCardElement("limit").textContent = limitReached ? `Maximaal ${limit} bronnen` : "";
	musicCardElement("add").disabled = !ready || !options.length ||
		limitReached || musicCardDraft.includes(null);
}

async function runMusicCardRequest(action, pendingMessage = "")
{
	if (musicCardBusy)
		return;
	musicCardBusy = true;
	musicCardElement("form").disabled = true;
	musicCardElement("reload").hidden = true;
	const message = musicCardElement("message");
	message.classList.remove("music-card-saved");
	message.textContent = pendingMessage;
	try
	{
		await action();
	}
	catch (error)
	{
		message.textContent = error.message;
		if (!musicCardView || !error.answered || error.status === 409 || error.status === 503)
		{
			musicCardView = null;
			musicCardDraft = [];
			musicCardElement("reload").hidden = false;
		}
	}
	finally
	{
		musicCardBusy = false;
		hideWaiting();
		musicCardElement("form").disabled = !musicCardSettings;
		renderMusicCardSources();
	}
}

function renderMusicCardList(selected)
{
	const select = musicCardElement("select");
	select.replaceChildren(new Option("Kies een muziekkaart", ""));
	for (const group of musicCardSettings.groups)
	{
		const element = document.createElement("optgroup");
		element.label = group.label;
		for (const card of group.cards)
		{
			const label = card.name + (card.configured ? "" : " · Nog in te stellen");
			element.append(new Option(label, card.code));
		}
		select.append(element);
	}
	select.value = selected || "";
}

async function readMusicCardSources()
{
	const code = musicCardElement("select").value;
	musicCardView = null;
	musicCardDraft = [];
	if (!code)
		return;
	const {mount, revision} = musicCardSettings;
	musicCardView = await postJSON("get_music_card_sources", {code, mount, revision});
	musicCardDraft = [...musicCardView.sources];
}

function loadMusicCards()
{
	return runMusicCardRequest(async () =>
	{
		const selected = musicCardElement("select").value;
		musicCardSettings = null;
		musicCardView = null;
		musicCardDraft = [];
		musicCardSettings = await postJSON("get_music_cards");
		renderMusicCardList(selected);
		await readMusicCardSources();
	});
}

async function saveMusicCardSources(draft, focus)
{
	await runMusicCardRequest(async () =>
	{
		const code = musicCardElement("select").value;
		const {mount, revision} = musicCardSettings;
		const sources = draft.filter(Boolean).map(({type, ref}) => ({type, ref}));
		musicCardSettings = await postJSON("save_music_card", {code, mount, revision, sources});
		renderMusicCardList(code);
		try
		{
			await readMusicCardSources();
		}
		catch (error)
		{
			error.message = "Muziekkaart opgeslagen. Opnieuw laden mislukt. " + error.message;
			throw error;
		}
		const message = musicCardElement("message");
		message.classList.add("music-card-saved");
		message.textContent = "✓ Opgeslagen";
	}, "Opslaan…");
	if (musicCardView && document.getElementById("music-cards").classList.contains("active"))
		focus()?.focus();
}

document.addEventListener("DOMContentLoaded", () =>
{
	musicCardElement("select").addEventListener("change", () => runMusicCardRequest(readMusicCardSources));
	musicCardElement("reload").addEventListener("click", loadMusicCards);
	musicCardElement("add").addEventListener("click", () =>
	{
		musicCardDraft.push(null);
		renderMusicCardSources();
		musicCardElement("sources").lastElementChild.querySelector("select").focus();
	});
});
