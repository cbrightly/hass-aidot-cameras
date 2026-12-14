# Names vulture reports as unused that are used, for a reason it cannot see.
# Read by the code health workflow (vulture treats each name below as a use).
# Never imported or run. Add a name only with the reason it is a false
# positive; dead code is removed, not listed here.

# Home Assistant defines these method signatures and passes the arguments
# whether or not an integration reads them:
width  # Camera.async_camera_image
height  # Camera.async_camera_image
discovery_info  # ConfigFlow.async_step_dhcp
entry_data  # ConfigFlow.async_step_reauth
media_type  # MediaPlayerEntity.async_play_media
