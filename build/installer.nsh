; Version 1.0.0 named its shortcuts "ضاد (Dhad)". The installer replaces them by itself. This catches
; the ones it misses, for example when a "Dhad" shortcut already existed beside them.
!macro customInstall
  Delete "$DESKTOP\ضاد (${PRODUCT_NAME}).lnk"
  Delete "$SMPROGRAMS\ضاد (${PRODUCT_NAME}).lnk"
!macroend
