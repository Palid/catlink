<div align="center">
  <h2>CatLink (New)</h2>
</div>

<p align="center">A maintained fork of <a href="https://github.com/hasscc/catlink">hasscc/catlink</a> with the Scooper Pro Ultra fully supported.</p>

<div align="center">
  <img src="https://play-lh.googleusercontent.com/eHPhN_fUDhdxMK4JAvlzjB5Mh-H72crLn2U3Khk37lzolNg2CTDgZXkB5bjPiM3CDqM" alt="CatLINK Logo" width="100">
  <span style="font-size: 50px; margin: 0 20px;">+</span>
  <img src="https://upload.wikimedia.org/wikipedia/en/thumb/4/49/Home_Assistant_logo_%282023%29.svg/2048px-Home_Assistant_logo_%282023%29.svg.png" alt="Home Assistant Logo" width="100">
</div>

<div align="center">
  <h3>Made easy, for 😸 lovers.</h3>
</div>

<br>

<div align="right">
  <span style="margin-right: 10px; font-size: 16px; font-style: italic">Spotted the issue?</span>
  <a href="https://github.com/Palid/catlink/issues/new?assignees=&labels=bug%2Ctriage&template=bug_report.md&title=%5BBug%5D%3A+" target="_blank" style="text-decoration: none;"><span style="background-color: #f44b42; border: none; color: white; padding: 10px 20px; text-align: center; text-decoration: none; display: inline-block; font-size: 16px; margin: 4px 2px; cursor: pointer; border-radius: 4px;">Report a Bug</span></a>
</div>

---

### Table of Contents

- [Features](#features)
- [Installation](#installation)
  - [HACS (custom repository)](#hacs-custom-repository)
  - [Manually](#manually)
- [Supported Devices and Operations](#supported-devices-and-operations)
  - [Scooper Pro Ultra](#scooper-pro-ultra)
  - [Other Devices](#other-devices)
- [How to Configure?](#how-to-configure)
- [One Session per Account](#one-session-per-account)
- [Services (Optional)](#services-optional)
- [Does this work without the cloud?](#does-this-work-without-the-cloud)
- [Camera live view](#camera-live-view)
- [Where the camera's video goes](#where-the-cameras-video-goes-and-keeping-it-off-the-cloud)
- [Changelog](#changelog)
- [How to contribute?](#how-to-contribute)
- [Disclaimer on Using Logos](#disclaimer-on-using-logos)

The CatLink (New) custom integration connects a CatLink Account to Home Assistant, so the litter boxes, feeders, fountains and Cats on that Account can be monitored, controlled and automated. It reaches Devices through the CatLink Cloud and, for the Scooper Pro Ultra, the Aliyun Channel.

#### Features:

- **Scooper/Litterbox Device Integration**: Effortlessly connect your CatLINK Scooper and Litterbox devices to Home Assistant, enabling centralized control and monitoring within your smart home environment.

- **Scooper Pro Ultra**: Live status, cleaning actions, work mode, device settings, timed-cleaning schedules and the camera's live view. See [Scooper Pro Ultra](#scooper-pro-ultra).

- **Email or phone sign-in**: Sign in with the Email or the phone number you use in the CatLink app. The region is discovered automatically.

- **Status Monitoring**: Track essential metrics such as work status, alarm status, weight, litter weight, cleaning times, and more, refreshed from the cloud on the interval you choose.

- **Mode Selection**: Choose between different modes of operation (Auto, Manual, Time) to customize the behavior of your CatLINK devices according to your needs and preferences.

- **Advanced Actions**: Perform specific actions such as initiating a clean cycle, pausing the device, or changing the litter bag directly from Home Assistant.

- **Comprehensive Logging**: Access detailed event logs for all activities, including manual and auto-clean events, cat visits with associated cat details, and other device operations. This feature helps you keep track of your pets' habits and the device's performance.

- **Customizable Alerts and Automations**: Set up notifications and automate tasks based on the state of your CatLINK devices. For example, receive alerts when the litterbox is full or automatically start a cleaning cycle during quiet times.

- **Entity Attributes**: The integration exposes various attributes related to your CatLINK devices, such as litter weight, total and manual clean times, alarm status, and more, allowing for detailed customization and automation.

---

# Installation:

Requires Home Assistant 2026.2 or newer.

This fork installs to the same `custom_components/catlink` folder, under the same `catlink` domain, as upstream CatLink, so only one of the two can be installed at a time. If you installed upstream CatLink through HACS, remove it in HACS before downloading this one. Config entries you already have use the same domain and are picked up by this fork.

### HACS (custom repository)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?category=integration&owner=Palid&repository=catlink)

Or add it by hand:

1. In HACS, open the three-dot menu → **Custom repositories**.
2. Add `https://github.com/Palid/catlink` with the category **Integration**.
3. Find **CatLink (New)** in HACS, download it, and restart Home Assistant.

### Manually

#### Method 1: Manual installation via Samba / SFTP
> Download this repository and copy its `custom_components/catlink` folder to the `custom_components` folder in your Home Assistant config folder, then restart Home Assistant.

#### Method 2: One-line shell via SSH / Terminal & SSH add-on
```shell
wget -O - https://get.hacs.vip | DOMAIN=catlink REPO_PATH=Palid/catlink ARCHIVE_TAG=main bash -
```

#### Method 3: shell_command service
1. Copy this code to file `configuration.yaml`
    ```yaml
    shell_command:
      update_catlink: |-
        wget -O - https://get.hacs.vip | DOMAIN=catlink REPO_PATH=Palid/catlink ARCHIVE_TAG=main bash -
    ```
2. Restart HA core
3. Call this [`service: shell_command.update_catlink`](https://my.home-assistant.io/redirect/developer_call_service/?service=shell_command.update_catlink) in Developer Tools
4. Restart HA core again

## Supported Devices and Operations

### Scooper Pro Ultra

<div align="center">
  <img src="https://www.catlinkus.com/cdn/shop/files/ULTRA3_832ba0c1-c1b6-4ec0-ba8a-6ec5122897dd_610x610_crop_center.webp?v=1768480746" alt="Scooper Pro Ultra" width="150">
</div>

The Scooper Pro Ultra reports its live status and takes its cleaning commands only over the Aliyun Channel, Alibaba Cloud's IoT service. Its counters, schedules and some settings come from the CatLink Cloud. The config entry needs the Aliyun app key and secret for it (see [How to Configure?](#how-to-configure)).

| Platform | Entities | Reached over |
| --- | --- | --- |
| Sensor | `status` (such as idle, cleaning, emptying, levelling, paused), `litter_balance` (%), `weight`, `wifi_signal` (dBm), `firmware` | Aliyun Channel |
| Sensor | `litter_remaining_days`, `deodorant_countdown`, `total_clean_time`, `schedules` (the schedule list as an attribute), `about`, `error`, `last_log` | CatLink Cloud |
| Binary sensor | `problem` (the reason as an attribute), `bin_full`, `bin_installed` | Aliyun Channel |
| Button | `clean`, `empty`, `level`, `pause`, `resume`, `cancel` | Aliyun Channel |
| Button | `reset_litter`, `reset_deodorant` | CatLink Cloud |
| Select | `work_mode` (induction, manual, timing) | read over the Aliyun Channel, set over the CatLink Cloud |
| Select | `indicator_light` and `fill_light` (off, on, auto), `litter_type` (clay, mixed) | Aliyun Channel |
| Switch | `child_lock`, `continuous_clean`, `prompt_sounds`, `soft_stool`, `camera_sleep` | Aliyun Channel |
| Switch | `quiet_mode`, `all_timings`, `auto_update_pet_weight` | CatLink Cloud |
| Number | `clean_delay` (1–60 min), `full_bin_threshold` (level 1–4), `levelling_duration` (level 1–4) | Aliyun Channel |
| Time | `quiet_start`, `quiet_end` (the quiet-mode hours) | CatLink Cloud |
| Camera | `camera`, live video and sound (see [Camera live view](#camera-live-view)) | set up over the Aliyun Channel, media over your LAN |
| Event | `camera_activity`, a sudden change in the camera's picture (see [Camera activity](#camera-activity)) | worked out from the camera's video in Home Assistant |
| Service | `catlink.record_clip` (see [Camera live view](#camera-live-view)) | media over your LAN |
| Service | `catlink.add_timing`, `catlink.update_timing`, `catlink.remove_timing`, `catlink.toggle_timing` (see [Services](#scooper-pro-ultra-schedules)) | CatLink Cloud |
| Service | `catlink.correct_visit` (see [Services](#correcting-which-cat-made-a-visit)) | CatLink Cloud |

Entity IDs follow the pattern `sensor.visual_pro_ultra_<last 4 of the MAC>_status`.

Actions over the Aliyun Channel, and the work mode, check the live status first and are refused when there is none. `clean`, `empty` and `level` run only when the Device is idle, reports no problem and its bin is not full; `pause` works only while it runs, `resume` only while it is paused, and `cancel` in either case. The work mode and the settings reached over the Aliyun Channel can be changed only while the Device is idle.

### Other Devices

Other models keep upstream's behaviour:

<div style="display: flex; justify-content: space-between; flex-wrap: nowrap; gap: 16px;">

  <div style="text-align: center; width: 33.33%;">
    <h3><a href="https://www.catlinkus.com/products/catlink-smart-litter-box-scooper-se">Scooper SE</a></h3>
    <img src="https://www.catlinkus.com/cdn/shop/files/CATLINK-Lite-01_757acadb-ebb8-4469-88c6-3ca3dd820706_610x610_crop_center.jpg?v=1691003577" alt="Scooper SE" width="150">
    <h4>Operations</h4>
    <ul style="text-align: left;">
      <li>Changing Operation Mode (Auto, Manual, Time)</li>
      <li>Actions (Cleaning, Pause, Change Garbage Bag)</li>
      <li>Wastebin Full flag</li>
      <li>Litter weight measurement</li>
      <li>Litter days left</li>
      <li>Deodorant replacement countdown in days</li>
      <li>(NEW) Reset litter and deodorant buttons</li>
      <li>Occupacy flag</li>
      <li>Cleaning count</li>
      <li>Knob status</li>
      <li>Garbage Tobe status</li>
      <li>Online status</li>
      <li>Logs & Errors</li>
      <li>Entities: sensor, binary sensor, select, switch, button</li>
    </ul>
  </div>

  <div style="text-align: center; width: 33.33%;">
    <h3><a href="https://www.catlinkus.com/products/catlink-self-cleaning-cat-litter-box-pro">Scooper PRO</a></h3>
    <img src="https://www.catlinkus.com/cdn/shop/files/1500-1500_610x610_crop_center.jpg?v=1691705114" alt="Scooper PRO" width="150">
    <h4>Operations</h4>
    <ul style="text-align: left;">
      <li>Changing Operation Mode (Auto, Manual, Time, Empty)</li>
      <li>Actions (Start, Pause)</li>
      <li>Deodorant replacement countdown in days</li>
      <li>Litter days left</li>
      <li>Litter weight measurement</li>
      <li>Reset litter and deodorant buttons</li>
      <li>Occupacy flag</li>
      <li>Cleaning count</li>
      <li>Temperature (Celsius)</li>
      <li>Humidity</li>
      <li>Online status</li>
      <li>Logs & Error</li>
      <li>Entities: sensor, binary sensor, select, switch, button</li>
    </ul>
  </div>

  <div style="text-align: center; width: 33.33%;">
    <h3><a href="https://www.catlinkus.com/products/catlink-ai-feeder-for-only-pet-young">Feeder Young</a></h3>
    <img src="https://web.archive.org/web/20221230071208im_/https://cdn.shopify.com/s/files/1/0641/0056/5251/products/3_cd58df89-6457-45af-a5c7-6ceb01272c40_700x.jpg?v=1657250711" alt="Feeder Young" width="150">
    <h4>Operations</h4>
    <ul style="text-align: left;">
      <li>Feed Button</li>
      <li>Food tray weight</li>
      <li>Online status</li>
      <li>Logs & Error</li>
      <li>Entities: sensor, binary sensor, button</li>
    </ul>
  </div>

</div>

#### Additional supported devices

<div style="display: flex; justify-content: space-between; flex-wrap: nowrap; gap: 16px;">

  <div style="text-align: center; width: 33.33%;">
    <h3>Open-X/C08</h3>
    <img src="https://www.catlinkus.com/cdn/shop/files/OPENX9_610x610_crop_center.webp?v=1767769832" alt="Open-X/C08" width="150">
    <h4>Operations</h4>
    <ul style="text-align: left;">
      <li>Operation Modes (Auto, Manual, Scheduled)</li>
      <li>Actions (Clean, Pause, Cancel, Pave)</li>
      <li>Litter data & Deodorant countdown</li>
      <li>Quiet mode, Child lock, Light, Tone</li>
      <li>Pet stats & Notice switches</li>
      <li>Entities: sensor, binary sensor, select, switch, button</li>
    </ul>
  </div>

  <div style="text-align: center; width: 33.33%;">
    <h3>PurePro Fountain</h3>
    <img src="https://www.catlinkus.com/cdn/shop/files/imgi_6_1_800x800_0f2d3807-c768-4891-a375-f56c0c9af190_610x610_crop_center.webp?v=1767511590" alt="PurePro Fountain" width="150">
    <h4>Operations</h4>
    <ul style="text-align: left;">
      <li>Operation Modes (Flowing, Eco, Smart)</li>
      <li>Water Level & Filter Life</li>
      <li>Water Temperature</li>
      <li>UV Sterilization tracking (UV_active)</li>
      <li>Heating, Light & Hair cleaning status</li>
      <li>Drinking Logs & Log Book</li>
      <li>Online status</li>
      <li>Entities: sensor, binary sensor, select</li>
    </ul>
  </div>

</div>

#### Cats

<div style="display: flex; justify-content: space-around;">

  <div style="text-align: center; width: 45%;">
    <h3>Smart collars (via the Cats integration)</h3>
    <img src="https://play-lh.googleusercontent.com/eHPhN_fUDhdxMK4JAvlzjB5Mh-H72crLn2U3Khk37lzolNg2CTDgZXkB5bjPiM3CDqM" alt="CatLINK smart collar" width="150">
    <h4>Operations</h4>
    <ul style="text-align: left;">
      <li>Activity and status sensors</li>
      <li>Weight and body metrics sensors</li>
      <li>Presence and last seen tracking</li>
      <li>Entities: sensor, binary sensor</li>
    </ul>
  </div>

</div>


### How to Configure?

> ! Read [One Session per Account](#one-session-per-account) first: signing Home Assistant in on the Account your phone uses signs the phone app out.

1. Settings → Devices & services → **Add integration** → **CatLink (New)**.
2. Choose how you sign in to the CatLink app: **Email and password**, or **Phone number and password**. Enter a phone number in full with its country code (e.g. +447911123456).
3. Pick the Devices to add and the refresh interval. Supported Devices are pre-selected.

The region is discovered automatically. Before signing in, the integration reads the CatLink Cloud's own country-to-server table and signs in on the server it names, trying the other regional servers only if that sign-in fails. The server it finds is stored with the entry, so re-authentication signs in once. Cats and Devices are discovered from the Account; the entry's **Configure** button changes the Devices and the refresh interval later.

**Weight units.** Weights of Cats are reported in kg. A Cat's toilet weight average is converted to kg when the CatLink Cloud names pounds as the unit next to the value. To see pounds, choose lb as the unit in the sensor's own settings, and Home Assistant converts the number.

**Units of the CatLink Account.** The entry's **Configure** button can set the weight and temperature units of the CatLink Account to **Metric (kg, °C)** or **Imperial (lb, °F)**. The CatLink app uses the same setting, so what it displays may change too. The CatLink Cloud reports a Cat's toilet weight average in the Account's weight unit, and the integration converts pounds to kg either way. The choice is applied each time the entry loads, so a change made in the app is set back then. The default, **Leave as it is**, never touches the Account. Other weight and temperature sensors keep their kg, g and °C labels whatever the Account uses. It is not known whether the CatLink Cloud sends their values in the Account's units, so check them after choosing **Imperial**. To see pounds or °F in Home Assistant, choose the unit in the sensor's own settings instead.

Adding the integration again for an Account that is already configured, with a different Email or phone number, offers to switch the existing entry over instead of adding a second one.

The sign-in form also has two optional fields, the Aliyun app key and secret. Leave them blank unless the Account owns a Scooper Pro Ultra; for an Account that owns one the form will not save without them, because the Aliyun Channel needs them for live status and cleaning. They are the Aliyun IoT app key and secret that the CatLink Android app uses; this integration does not ship them.

You can add or change the Aliyun credentials at any time from the integration's entry menu: Settings → Devices & services → CatLink (New), then the entry's three-dot menu → Reconfigure. A blank secret keeps the stored one, and while the entry is running the new pair is tried against Aliyun before it is saved. When an entry's Scooper Pro Ultra cannot open the Aliyun Channel, Home Assistant asks you to re-authenticate, and that form takes the credentials too.

## One Session per Account

The CatLink Cloud allows one Session per Account. Signing in anywhere starts a new Session and ends the previous one, an Eviction. When you sign Home Assistant in on the same Account you use on your phone, each poll reclaims the Session and evicts the phone app, while opening the phone app evicts Home Assistant. Neither side keeps the Session for long.

To keep both working, give Home Assistant its own Account:

1. Create a second CatLink Account (a separate Email or Phone).
2. In the CatLink phone app, share your Devices to that Account.
3. Configure this integration with the dedicated Account, or re-authenticate an existing entry to switch it over.

If Home Assistant detects repeated Evictions on one Account (three within an hour), it raises a repair issue pointing here so you can move to a dedicated Account; the issue clears after a day without an Eviction. If the Session cannot be reclaimed at all, Home Assistant asks you to re-authenticate.

To use the phone app, or run a probe script, without Home Assistant reclaiming the Session, pause sign-in. Each entry has a hidden **CatLink sign-in** switch, a configuration entity attached to no Device. Find it under Settings → Devices & services → Entities with hidden entities shown, or on the integration's entity list. While it is off, Home Assistant's background activity never signs in to the CatLink Cloud: requests with the current Session still go out, but once the Session is ended the entities become unavailable instead of reclaiming it, with no repair issue and no re-authentication prompt. Entity services, including `catlink.request_api`, do nothing while the entities are unavailable. The choice survives restarts. Re-authenticate and Reconfigure still sign in when you use them deliberately, and Configure signs in only when sign-in is not paused. Turn the switch on to resume: Home Assistant signs in once if it needs to and refreshes.

## Services (Optional)

#### Request API

`catlink.request_api` calls any CatLink Cloud endpoint using the target entity's Account Session. This is the escape hatch for anything this integration does not model yet. The target entity only selects which Account's Session signs the request; it does not have to be related to the endpoint you call. `params` must be a mapping.

The response is returned as service response data, so scripts and automations can use it. It is also shown as a persistent notification by default; pass `throw: false` to suppress it.

> ! Warning: there is no denylist, so this can also reach destructive endpoints, such as unbinding a Device. Only call endpoints you trust.

Read-only call, no parameters:

```yaml
service: catlink.request_api
target:
  entity_id: sensor.scooper_xxxxxx_state # Any sensor entity on the Account
data:
  api: token/device/union/list/sorted
```

Call with parameters:

```yaml
service: catlink.request_api
target:
  entity_id: sensor.scooper_xxxxxx_state
data:
  api: token/litterbox/aboutDevice
  params:
    deviceId: "1234567890"
```

#### Scooper Pro Ultra schedules

`catlink.add_timing`, `catlink.update_timing`, `catlink.remove_timing` and `catlink.toggle_timing` manage a Scooper Pro Ultra's timed cleanings. Target any sensor entity of that Device; the `schedules` sensor lists the current schedules, with their ids, in its `schedules` attribute. Times are `HH:mm`.

```yaml
service: catlink.add_timing
target:
  entity_id: sensor.visual_pro_ultra_xxxx_schedules
data:
  time: "09:30"
```

#### Correcting which cat made a visit

When a Scooper Pro Ultra labels a visit with the wrong cat, `catlink.correct_visit` changes it, as the record correction in the CatLink app does. Target exactly one sensor entity of that Device: a Device or area target fans out to every sensor and sends one correction for each. Only the Device owner can do this.

| Field | Required | Value |
| --- | --- | --- |
| `visit_id` | yes | The `id` of a record with `type` 99 in the `logs` attribute of the `last_log` sensor |
| `cat` | yes | The pet id (the `pet_id` attribute of the Cat's `status` sensor) or the cat's name, in any case |
| `kind` | no | `pee`, `poop` or `unknown`. Left out, the value already on the visit is kept; needed when the visit is not among the records read |

```yaml
service: catlink.correct_visit
target:
  entity_id: sensor.visual_pro_ultra_xxxx_last_log
data:
  visit_id: "123456"
  cat: Pixel
response_variable: correction
```

The response is a mapping keyed by the targeted entity id, so in the example above the fields are read as `correction['sensor.visual_pro_ultra_xxxx_last_log'].confirmed`. Each entry holds `visit_id`, `from_pet_id`, `to_pet_id` and `confirmed`. `confirmed` is `true` when the log, read again, shows the new cat, `false` when it shows another one, and empty when the visit is not among the records read.

The integration reads the latest 10 records of today. A visit outside them can still be submitted, with `from_pet_id` empty unless Home Assistant has seen the visit before; the app says only today's visits can be changed, and whether the CatLink Cloud refuses older ones is not known.

#### The `catlink_visit_reassigned` event

Fired on the Home Assistant event bus when a visit moves to another cat, whether it was corrected with `catlink.correct_visit` or in the phone app. Corrections made in the app are noticed only for visits among the records read, and only for visits Home Assistant has already seen since it started.

| Data | Value |
| --- | --- |
| `device_id` | The CatLink id of the Device |
| `visit_id` | The id of the visit |
| `time` | The time on the visit record, when known |
| `from_pet_id`, `from_cat` | The previous cat, when known |
| `to_pet_id`, `to_cat` | The new cat; the name is empty when the Account has no such cat |

```yaml
trigger:
  - platform: event
    event_type: catlink_visit_reassigned
action:
  - service: persistent_notification.create
    data:
      message: >-
        Visit at {{ trigger.event.data.time | default('unknown time', true) }} moved to {{ trigger.event.data.to_cat }}
```

## Does this work without the cloud?

Short answer: **no.** This integration reaches your Devices only through the
CatLink Cloud and the Aliyun Channel; there is no Local Control (state and
commands exchanged directly between Home Assistant and a Device over your home
network). A spike against a real Scooper Pro Ultra — static analysis of the
CatLink app plus consented network probes of the Device — found no local channel:
no CoAP/ALCS service answered, and the app itself never talks to a Device on the
home LAN at runtime (the only direct LAN contact is one-shot Wi-Fi provisioning).

If the internet or the vendor cloud is down, the Devices go unavailable. The
full write-up, evidence, and the follow-up worth doing instead (cloud
resilience: keep last-known state offline, receive state by push rather than
polling) are in [`docs/local-control-spike.md`](docs/local-control-spike.md).

## Camera live view

Each Scooper Pro Ultra gets a camera entity, `camera.visual_pro_ultra_<last 4 of the MAC>_camera`, that shows the camera's live video with sound.

**Media stays on your LAN; only the setup uses the cloud.** To start watching, Home Assistant asks the cloud for a session through the Aliyun Channel, then exchanges connection details with the camera over a vendor WebSocket. That exchange carries no video. The video and sound then flow straight from the camera to Home Assistant over your home network. Home Assistant connects only to the camera's private addresses and never uses the vendor's cloud relay, so live view keeps working with both firewall levels in [Where the camera's video goes](#where-the-cameras-video-goes-and-keeping-it-off-the-cloud). Inside Home Assistant the stream is served as RTSP on the loopback address (`127.0.0.1`) only, and Home Assistant's built-in go2rtc plays it in your browser. Because the setup still needs the cloud, this is not Local Control (see [Does this work without the cloud?](#does-this-work-without-the-cloud)).

**On demand, unless you set a pre-roll.** By default the camera streams only while something is watching. Opening the camera starts a session, which takes a couple of seconds. When the last viewer leaves, the session closes about 10 seconds later, so reloading a page reuses it. Every viewer of the same camera shares one session. Home Assistant's **Preload stream** camera setting keeps a stream open all the time, which turns on demand into always-on; leave it off unless you want the camera streaming around the clock.

**Pre-roll.** To make a clip start before the event that triggered it, open the entry's **Configure** and set **Pre-roll seconds** on the camera step (0, the default, turns it off). **Restart Home Assistant after changing it:** until then the camera keeps the old value, also when the entry is reloaded. Home Assistant then keeps the session open around the clock and holds the last seconds of video and sound in memory, at about 0.2 MB a second. The video is written nowhere until you ask for a clip with `catlink.record_clip`; it only crosses your LAN, at about 16 GB a day. The entity then reports `streaming` for as long as the camera delivers. When the camera drops out, Home Assistant reconnects at once, and more slowly if it keeps dropping out; each reconnection asks the cloud for a new session. While the camera is switched off nothing is attempted, and it can take up to a minute after switching it on before the video is back.

**`catlink.record_clip`** writes the last `lookback` seconds and the next `duration` seconds, with sound, to an MP4 file:

```yaml
service: catlink.record_clip
target:
  entity_id: camera.visual_pro_ultra_xxxx_camera
data:
  filename: /media/litter_box/visit.mp4
  lookback: 10 # Default 0, at most the pre-roll
  duration: 30 # Default 30
```

The clip starts at the keyframe before the lookback, so up to about 1.5 seconds earlier. Without a pre-roll it records from the call on, once the session is up. The path must be in your media folder or in [`allowlist_external_dirs`](https://www.home-assistant.io/integrations/homeassistant/#allowlist_external_dirs); a missing folder there is created. The clip grows in `<filename>.tmp`, with the lookback on disk about a second after the call, and gets its final name when it is complete, which is when the action returns. Stopping the script or automation that runs the action, or reloading the entry, ends the clip early and keeps what was captured, as a complete file. Clips may overlap, but not under the same filename: the later one is refused. The action also fails with the reason when the path is not allowed or is a directory, the camera is switched off, the session cannot be set up, no video arrives or the file cannot be written; none of these leaves a new file. It also fails when the storage falls about 80 seconds behind the camera, but then keeps the file written so far. The video stays H.265 whichever codec you choose, and the sound is converted to AAC.

**Still images.** The camera's picture on a dashboard is the last keyframe of the most recent session, so refreshing a card never starts the camera. Until the camera has been watched once since the integration loaded, there is no picture.

**Switched off.** While the camera is switched off (its sleep mode), the entity reports it as off, no session is attempted, and asking for the stream fails at once.

**Recording and stream requests wait for the session.** `camera.record`, `camera.play_stream` and a request for the HLS stream wait until the session delivers video. If it cannot be set up, they fail with a message that names the camera and the reason, such as `stream/query failed: auth error`, instead of waiting for ever; on a switched-off camera they are refused. A recording starts at the camera's next keyframe, about two seconds after the session is up. Only one `camera.record` can run at a time: another one started meanwhile fails with an error that the stream is already recording, where earlier versions of this integration, on recent Home Assistant versions, waited for their turn. `catlink.record_clip` has no such limit.

**H.265 or H.264.** The camera sends H.265 video and G.711 A-law sound, and by default both are passed through untouched. Chrome 136 or newer, Edge and Safari can usually play H.265, depending on your hardware; Firefox cannot. For Firefox, open the entry's **Configure**, keep the Scooper Pro Ultra selected, and choose **H.264** on the camera step. go2rtc then transcodes the video with ffmpeg while someone watches. That costs a lot of CPU, a software H.265 decode plus an H.264 encode at 720×1280 and about 22 frames a second, which a small host such as a Raspberry Pi may struggle with. The choice applies only to what go2rtc plays: Home Assistant's HLS fallback, `camera.record` and `camera.play_stream` keep working in H.264 mode, with the camera's H.265. If you set an orientation for the camera in Home Assistant, go2rtc already transcodes it to H.264 to apply the orientation, and H.264 mode adds no second transcode.

**HLS fallback and `camera.record` are video only.** When a browser cannot use WebRTC, Home Assistant falls back to HLS. That fallback, `camera.record` and `camera.play_stream` go through Home Assistant's `stream` component, which always gets the camera's H.265, whichever codec you choose, and keeps only AAC and MP3 sound, so it drops the camera's A-law audio. A Home Assistant install without go2rtc has only this path, so its live view is video only.

**go2rtc on the same host only.** The stream is served on `127.0.0.1` of the Home Assistant host, so only a go2rtc on that host can use it: the one built into Home Assistant, or a separate go2rtc on the same machine that Home Assistant's go2rtc integration points at by URL. If Home Assistant or that go2rtc runs in a container, the container needs the host's network. A go2rtc on another machine cannot reach the stream, and live view will not play through it.

**The local URL in logs.** The stream's URL carries a token in its path. Home Assistant's own `stream` component may write that URL to its log: at debug level, and in its error messages when it cannot open or read the stream. The token works only from the Home Assistant host and changes every time the integration reloads.

**No sign-ins of its own.** Live view uses the CatLink Session and the Aliyun Channel that Home Assistant already holds, and adds no sign-ins of its own. When the Aliyun Channel needs a new authorisation code and the CatLink Session has ended, Home Assistant signs in for it as it would for any other request, which evicts your phone app if it uses the same Account. To prevent that, [pause sign-in](#one-session-per-account) with the **CatLink sign-in** switch: while it is paused and the Session has ended, the camera becomes unavailable like the other entities instead of signing in.

**What it needs:**

- The Aliyun app key and secret the Scooper Pro Ultra already needs (see [How to Configure?](#how-to-configure)).
- Home Assistant on the same network as the camera. Home Assistant offers the camera the private IPv4 addresses of the network adapters enabled under Settings → System → Network, and it always sends first. If the camera sits on an isolated IoT VLAN, allow UDP from Home Assistant to the camera; a stateful firewall then lets the camera's replies back.
- Home Assistant's `ffmpeg`, `network` and `stream` integrations, which load automatically.

Not yet known: how long one session can last, whether the phone app can watch while Home Assistant does, and whether a switched-off camera would wake up for a viewer.

### Camera activity

`event.visual_pro_ultra_<last 4 of the MAC>_camera_activity` fires when the camera's picture changes suddenly, usually one to two seconds after the change. Use it to act on a cat's arrival sooner than the weight sensor allows.

- **What sets it off.** Any sudden change of the whole picture: the box's lamp coming on when a cat arrives, a cat moving in daylight, the drum turning, a hand refilling the litter, or a light being switched in the room. It cannot tell these apart, and it also fires when a cat leaves. Combine it with the `weight` sensor to know whether a cat is inside.
- **Quiet after each event.** It does not fire again for about 72 seconds: a 60-second pause, then about 12 seconds to learn the new picture. The same 12 seconds pass after the camera starts streaming or reconnects. A cat that arrives in that time is missed, so keep a weight trigger as a fallback.
- **Only while the camera streams.** Nothing is noticed while the session is closed. That means it works while someone watches or records, or around the clock when **Pre-roll seconds** is above 0 (see **Pre-roll** in [Camera live view](#camera-live-view)). While [sign-in is paused](#one-session-per-account) and the Session has ended, the entity is unavailable like the integration's other entities, so activity then does not reach automations.
- **Faster weight.** After each event Home Assistant reads the Device's live values over the Aliyun Channel every 5 seconds for 75 seconds, instead of waiting for the next regular update. A new event starts the 75 seconds again. A read that fails or is rejected only skips its turn. The reads end early when sign-in is paused, the authorisation fails, or a read takes longer than 15 seconds; the regular updates go on.
- **Was the weight really read?** When a read fails, the `weight` sensor keeps its old value. Its `read_at` attribute is the time of the last successful read, in UTC, and is empty until there has been one. That is when the cloud answered with a weight, not when the Device measured it, so a Device that has lost its cloud connection can still look freshly read. Treat a weight that is not a number, such as `unknown` or `unavailable`, as not known, never as 0. An automation should take a flat weight to mean "no cat" only when `read_at` is recent, for example `{{ now() - as_datetime(state_attr('sensor.visual_pro_ultra_xxxx_weight', 'read_at'), as_datetime(0)) < timedelta(seconds=30) }}`.
- **Made for this camera.** The detector reads how coarsely the camera compresses each frame, without decoding the video, and is tuned for the Scooper Pro Ultra. If the camera's video format ever changes in a way it does not know, it stays silent.

The state is the time of the last event. Its attributes are `event_type` (always `activity`), `baseline_qp` (the usual compression level before the change) and `fast_qp` (the level just after it). In an automation, ignore the entity coming back from unavailable, which is not a new event:

```yaml
trigger:
  - platform: state
    entity_id: event.visual_pro_ultra_xxxx_camera_activity
    not_from: unavailable
    not_to: unavailable
```

## Where the camera's video goes (and keeping it off the cloud)

The Scooper Pro Ultra has a built-in camera. This section describes where its video actually travels — based on a packet capture of a real Device on an isolated network — and how to keep the live feed from leaving through Alibaba Cloud. It documents Device behaviour; the camera entity this integration adds, which keeps working at both levels below, is described in [Camera live view](#camera-live-view).

**The live video is peer-to-peer, not cloud-relayed.** When you open the live view, the viewer (the phone app, or anything that speaks the vendor's protocol) and the camera form a direct connection, using Aliyun's LinkVisual service only as a broker to punch through NAT (STUN/ICE). The frames then flow straight between the two:

- **On the same network**, the camera streams directly to the viewer over the LAN. The frames never leave your network.
- **From outside**, the camera streams directly to the viewer across the internet over a hole-punched peer-to-peer connection. The frames go to your device, not to a cloud server.

**What the camera does send to Alibaba Cloud** is the control channel (MQTT — the cleaning commands and status this integration uses) and telemetry/logs (an Aliyun SLS endpoint, `link-visual-…log.aliyuncs.com`). So the cloud learns *when* you watch and operate the Device, but while peer-to-peer succeeds it does not receive the video.

**The one path that would route video through the cloud** is a fallback relay: the camera continually tries to open an outbound connection to an Aliyun streaming relay (hostname pattern `iotx-vision-streaming-rtmp-*.aliyuncs.com`, **TCP port 8000**) and would push the stream there as a plain `rtmp://` push if a direct peer-to-peer connection could not be formed. The relay host and port are handed to the Device by the cloud at stream-setup time, not fixed in firmware.

### Keeping the feed off the cloud

All of this is done at your **router/firewall**, matched on the **camera's source IP** (put the Device on an isolated IoT VLAN first, so these rules only affect the camera). Two things to know before the rules:

- **The camera ignores the DNS you hand it** — it queries `8.8.8.8` directly and reaches its endpoints by raw IP. So DNS-based blocking (Pi-hole / AdGuard) does nothing here; you need **firewall rules on IPs/ports**, not domain blocklists. (The hostnames below are what those IPs resolve to, for reference.)
- There are two levels, depending on whether you still want **remote** viewing.

**Level 1 — keep the feed off Alibaba Cloud (remote viewing still works).**
Block the camera's outbound **TCP 8000** to the internet — the relay `iotx-vision-streaming-rtmp-*.aliyuncs.com`. Live viewing keeps working (it uses the direct peer-to-peer path), and the one path that would route video *through* Aliyun is cut. Optionally also block the telemetry — the SLS log endpoint `link-visual-*.log.aliyuncs.com` on **TCP 443** — to stop the "when you watch" logs. Because that endpoint is a load-balanced IP pool reached by raw IP, block it by its **resolved IP range**, not by name (in one capture it was `47.252.97.x`). This is telemetry, not the video.

**Level 2 — fully contain the video to your LAN (no remote viewing).**
Remote viewing works by the camera sending the video **peer-to-peer straight to the viewer's public (e.g. cellular) IP**, hole-punched via STUN. To stop that while keeping local viewing, block the camera's **outbound UDP to the internet**, allowing only DNS and NTP so the Device stays online and time-synced. As three ordered rules (the ALLOWs must come **before** the BLOCK):

```
ALLOW  camera_ip -> any  UDP 53     # DNS (keep the Device online)
ALLOW  camera_ip -> any  UDP 123    # NTP (time sync, needed for TLS)
BLOCK  camera_ip -> any  UDP any    # STUN discovery + the P2P video media
```

This drops the STUN discovery and the outbound media, so remote live view spins and then fails, while **local (same-network) viewing is unaffected** — it uses LAN addresses, not the internet. With Level 2 in place the camera's video is physically **LAN-only**: it never reaches Alibaba Cloud and never reaches a remote viewer.

Notes and trade-offs:

- **Control still needs the cloud — leave it open.** These rules contain only the video. The camera still reaches Aliyun IoT over **TCP** (MQTT on `1883` plus the HTTPS Aliyun Channel this integration uses) for commands and status; don't block those or the Device goes offline. Keep **UDP 53/123** allowed for the same reason.
- **No remote app viewing after Level 2** — live view away from home will fail by design; same-network viewing still works.
- **Firewall by IP, not DNS.** Because the camera ignores handed DNS and dials by IP, every rule here is an IP/port firewall rule matched on the camera's source address.
- **Order matters.** If your firewall is first-match-wins (most are), the two UDP ALLOW rules must be evaluated before the UDP BLOCK, or the Device loses DNS and drops offline.
- **Point-in-time behaviour.** This reflects firmware observed on one Device; vendors can change it, so re-verify before relying on it.

## Changelog

See [`CHANGELOG.md`](CHANGELOG.md) for release notes.

### How to contribute?

Please visit [CONTRIBUTE](/CONTRIBUTE.md), and be aware of [this](/CODE_OF_CONDUCT.md).

---

### Disclaimer on Using Logos

<p style="font-size: 12px; color: gray;">
  <strong>Disclaimer on Using Logos:</strong> Please note that the logos used in this documentation, including the CatLINK and Home Assistant logos, are the property of their respective owners.
  <br><br>
  <em>Trademark Acknowledgment:</em> The CatLINK and Home Assistant logos are trademarks of their respective companies. This documentation uses these logos solely for informational and illustrative purposes. No endorsement by or affiliation with the trademark holders is implied.
  <br><br>
  <em>Usage Restrictions:</em> Ensure that you have the appropriate permissions or licenses to use these logos in your own materials. Unauthorized use of logos can result in trademark infringement or other legal issues.
  <br><br>
  <em>Modifications:</em> If you modify or resize the logos for use in your projects, ensure that the integrity of the logos is maintained and that they are not used in a misleading or inappropriate manner.
  <br><br>
  By using these logos in your documentation or materials, you acknowledge and agree to comply with all applicable trademark laws and the usage guidelines set by the respective trademark holders.
</p>
