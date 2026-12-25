# Changelog

## Unreleased

### Added
- Option **Units of the CatLink Account**, under the entry's **Configure**: **Metric (kg, °C)** or **Imperial (lb, °F)** sets the weight and temperature units of the CatLink Account, which the CatLink app shares, each time the entry loads. The default, **Leave as it is**, never touches the Account
- `catlink.correct_visit` service to change which cat a Scooper Pro Ultra visit is labelled with, and the `catlink_visit_reassigned` event, fired for corrections made with the service or in the phone app
- Pre-roll for the Scooper Pro Ultra's camera: an option that keeps the last seconds of video and sound in memory, with the camera then streaming around the clock over the LAN, and the `catlink.record_clip` action that writes them and the seconds that follow to an MP4 file. With the option at 0, the default, the camera still streams only on demand. A change of the option takes effect after Home Assistant is restarted
- `camera_activity` event entity for the Scooper Pro Ultra, fired while the camera streams when its picture changes suddenly, such as when a cat's arrival turns the box's lamp on. After each one the weight and the other live values are read every 5 seconds for 75 seconds
- `read_at` attribute on the Scooper Pro Ultra's `weight` sensor: the time of the last successful read, so that an automation can tell a weight that did not change from one that could not be read. It changes on every successful read, so the sensor now reports a state update each time and a `state` trigger on it without `from` or `to` runs on every read; to trigger on state changes but not on changed attributes, set `to: ~`, or give a `from` or `to`

### Fixed
- A Cat's toilet weight average was shown in pounds labelled as kg when the CatLink Cloud reports it in pounds. It is now converted to kg when the cloud names pounds as the unit, and left as it is otherwise. Values Home Assistant already recorded stay as recorded; history is not rewritten
- A unit chosen in a sensor's own settings now converts the value instead of only changing its label. This applies to a Cat's weight and toilet weight average, the feeder's weight and the Scooper's temperature. If you had already chosen another unit for one of them, its number changes at the update: check automations that use it; values already recorded stay as recorded. In installations that use Fahrenheit, the Scooper temperature was shown as the Celsius number labelled °F and is now converted

### Changed
- Actions on the Scooper Pro Ultra's camera no longer wait for one another, whether or not a pre-roll is set. On recent Home Assistant versions, a `camera.record` started while another one is running used to record after it; it now fails at once because the stream is already recording

## 2.2.0 - 2026-10-30

### Added
- Email and password sign-in alongside the phone number; a config entry is keyed on the CatLink Account, so one Account cannot be configured twice (#13)
- Scooper Pro Ultra settings over the CatLink Cloud: quiet mode and its hours, timed-cleaning schedules with the `add_timing`, `update_timing`, `remove_timing` and `toggle_timing` services, litter and deodorant resets, and cat-weight auto-update (#18)
- Scooper Pro Ultra live status and actions over the Aliyun Channel: status, litter balance, weight, Wi-Fi signal, firmware, problem and bin sensors, clean, empty, level, pause, resume and cancel buttons, the work mode select and the remaining device settings. The Aliyun app key and secret are entered in the config flow and stored in the config entry (#21)
- Reconfigure for the Aliyun credentials from the entry's three-dot menu (#25)

### Fixed
- Session Eviction handled honestly: detected in one place and reclaimed with a single retry, a repair issue after repeated Evictions, and re-authentication when the Session cannot be reclaimed (#17)
- Region discovered from the CatLink Cloud's country table before signing in instead of guessed by signing in on each regional server in turn; re-authentication signs in once on the stored region (#19)
- Entity IDs created in their platform's domain (`sensor.`, `switch.` and so on) instead of `catlink.`, ahead of Home Assistant 2027.5 rejecting the old form. Entities already in the entity registry are expected to keep their IDs; entity IDs of existing installs may still change, so check automations after upgrading (#12)
- Missing cloud values reported as unknown instead of 0, without an error logged on every poll (#14)
- Passwords longer than 16 characters are encrypted before sign-in (#13)
- `catlink.request_api` registered on config-entry setup, returning the response as service response data (#15)
- Tests: the platform allow-list covers `number` and `time` (#20), and the service tests give the mocked Account a string id (#24)

### Changed
- Renamed to CatLink (New) in HACS and in Settings → Devices & services; the documentation and issue tracker links and the code owner point at the fork, `Palid/catlink`. The domain stays `catlink`
- HACS requires Home Assistant 2026.2.0 or newer
- Scooper Pro Ultra pre-selected in the config flow as a supported Device (#18)
- Domain glossary and architecture decision records (#11), and the Local Control spike write-up, `docs/local-control-spike.md`, whose verdict is no-go (#16)

## 2.1.1 - 2026-02-06

### Added
- Open-X/C08 device support (thanks to this nice repo: https://github.com/eulemitkeule/pycatlink)
- Limited Scooper Pro Ultra support
- Reset litter and reset deodorant buttons for litterbox
- Config flow coverage for discovery, reauthentication, and options
- Test suite additions and GitHub Actions workflow for tests

### Fixed
- Device detail parsing fallback when API payloads are incomplete
- Home Assistant 2026.2.0 compatibility issues

### Changed
- Device and entity organization with new helpers and logs mixin
