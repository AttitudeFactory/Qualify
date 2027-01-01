# Internal and one-screen components

Part of the catalog of [qualify-ui](../SKILL.md), checked by the same test. Mostly drawn by the
shell or built for one screen: read the docstring before reusing one elsewhere.

| Need | Components | State |
|---|---|---|
| Sidebar, its header and footer (drawn by `app_shell`) | `sidebar`, `tenant_block`, `logout_action` | ready |
| Menu entry icons, busy ring, `/design` sample | `nav_icon`, `mention_icon`, `busy_icon`, `nav_entry_sample` | ready |
| Phone bottom bar (drawn by `app_shell`) | `bottom_bar_frame`, `bottom_bar_link`, `bottom_bar_more` | ready |
| Open business: logo, phone header chip | `business_logo`, `business_chip` | ready |
| Deprecated no-op, draws nothing: do not use | `session_badge` | ready |
| App loader before JavaScript arrives | `boot_loader` | ready |
| Browser back/forward restores in-place state and wizard drafts | `route_history`, `flow_sync` | ready |
| Play a stretch of a video in its own picture | `clip_player`, `clip_player_script`, `clip_player_notice`, `clip_player_renew` | ready |
| Live preview of the video editor | `edit_preview`, `edit_preview_script`, `edit_sequence_preview`, `edit_sequence_script` | ready |
| «Arma tu video» timeline and its place on screen | `timeline`, `timeline_layout`, `timeline_script` | ready |
| Timeline actions, «Agregar», block and join panels | `timeline_actions`, `timeline_add`, `timeline_panel`, `timeline_join_panel` | ready |
| «Texto en pantalla» panel of the editor | `text_panel` | ready |
| «Logo» panel of the editor: version, size, take it off | `logo_panel` | ready |
| Thumbnails in the publish gallery (they return a `Var`) | `gallery_preview_capture_anchor`, `video_frame_preview_src`, `gallery_image_preview_capture_anchor` | ready |
| Crop notice of the publish gallery (a `Var`) | `gallery_crop_warning` | ready |
| `<img>` with load/error events (drawn by `media_thumb`: use that) | `LoadingImg` | ready |
