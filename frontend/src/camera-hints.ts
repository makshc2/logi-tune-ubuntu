// Control ids of the V4L2 settings the panel shows for the camera (see LABEL_KEYS in backend/camera.py).
export const CAMERA_HINT_IDS = [
  '00980900', '00980901', '00980902', '0098090c', '00980913', '00980918', '0098091a', '0098091b',
  '0098091c', '009a0901', '009a0902', '009a0903', '009a0908', '009a0909', '009a090a', '009a090c',
  '009a090d'
]

export function hintKey(settingKey: string): string | null {
  const id = /^v4l2_([0-9a-f]{8})$/.exec(settingKey)?.[1]
  return id && CAMERA_HINT_IDS.includes(id) ? `camera.hint.${id}` : null
}

// A click on the info button fires mouseenter, focus and click: all three only open the hint.
export function openHintState(_current: string, key: string): string {
  return key
}

export function closeHintState(current: string, key: string): string {
  return current === key ? '' : current
}
