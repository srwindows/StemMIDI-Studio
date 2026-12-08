#!/bin/zsh
# Instalador de motores de ejecución 2.1.467. No contiene corpus.
set -eu
umask 077
workspace="${STEMMIDI_WORKSPACE:?}"
engines="${STEMMIDI_ENGINE_BASE:?}"
status_file="${STEMMIDI_BOOTSTRAP_STATUS:?}"
url="https://github.com/srwindows/StemMIDI-Studio/releases/download/v2.1.467"
for tool in /usr/bin/curl /usr/bin/shasum /usr/bin/awk /usr/bin/tar /usr/bin/unzip /bin/mv; do
 [[ -x "$tool" ]] || { print -u2 "Falta una utilidad del sistema macOS: $tool. Repara macOS antes de instalar StemMIDI."; exit 69; }
done
mkdir -p -- "$workspace/models" "$engines"
lock="$engines/.instalacion.lock"
if ! mkdir -- "$lock" 2>/dev/null; then
 # Una sesión interrumpida puede dejar un cerrojo. Sólo recuperar si su PID
 # consta y ya no existe; nunca competir con una instalación activa.
 if [[ -f "$lock/pid" ]]; then
  owner="$(<"$lock/pid")"
  if [[ "$owner" == <-> ]] && ! kill -0 "$owner" 2>/dev/null; then
   /bin/mv -- "$lock" "$lock.interrumpida.$$" || exit 75
   /bin/rm -f -- "$lock.interrumpida.$$/pid"; rmdir -- "$lock.interrumpida.$$" 2>/dev/null || true
   mkdir -- "$lock" || exit 75
  else print -u2 "Otra instalación está en curso."; exit 75; fi
 else print -u2 "Otra instalación está preparando el cerrojo. Vuelve a abrir StemMIDI."; exit 75; fi
fi
print -r -- $$ > "$lock/pid"
cleanup(){ rm -f -- "$lock/pid"; rmdir -- "$lock" 2>/dev/null || true; }
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
report(){ print -r -- "$1" > "$status_file.tmp"; mv -f -- "$status_file.tmp" "$status_file"; }
hash_of(){ /usr/bin/shasum -a 256 -- "$1" | /usr/bin/awk '{print $1}'; }
sentinels="${0:A:h}/integridad_motores.tsv"
[[ -f "$sentinels" ]] || exit 75
sentinel_ok(){
 local package="$1" rel="$2" file="$3" expected
 [[ -f "$file" && ! -L "$file" ]] || return 1
 expected="$(/usr/bin/awk -F '\t' -v package="$package" -v rel="$rel" '$1==package && $2==rel {print $3}' "$sentinels")"
 [[ ${#expected} == 64 && "$(hash_of "$file")" == "$expected" ]]
}
install_one(){
 local kind="$1" name="$2" hash="$3" target="$4" count="$5"; shift 5
 local suffix archive marker valid=1 stage source backup
 local -a required
 required=("${(@f)$(/usr/bin/awk -F '\t' -v package="$name" '$1==package {print $2}' "$sentinels")}")
 [[ ${#required} -gt 0 && -n "$required[1]" ]] || { print -u2 "No hay inventario de dependencias: $name"; return 1; }
 [[ "$kind" == zip ]] && suffix=zip || suffix=tar.gz
 archive="$name-v467.$suffix"
 [[ -f "$target/.stemmidi-package-sha256" && "$(<"$target/.stemmidi-package-sha256")" == "$hash" ]] || valid=0
 for marker in "${required[@]}"; do sentinel_ok "$name" "$marker" "$target/$marker" || valid=0; done
 [[ "$valid" == 1 ]] && return 0
 report "Paquete $count de $total · $name: preparando" || return 1
 stage="$(mktemp -d "${target:h}/.stemmidi-stage.XXXXXX")" || return 1
 (
  set -e
  trap 'rm -rf -- "$stage"' EXIT
  trap 'exit 130' INT TERM HUP
  if [[ -n "${STEMMIDI_QA_PACKAGE_SOURCE:-${STEMMIDI_LOCAL_PACKAGE_SOURCE:-}}" ]]; then
   source="${STEMMIDI_QA_PACKAGE_SOURCE:-$STEMMIDI_LOCAL_PACKAGE_SOURCE}/$archive"
   report "Paquete $count de $total · $name: leyendo archivo local"
   [[ -f "$source" && ! -L "$source" ]] || { print -u2 "Paquete local ausente o no válido: $archive"; exit 1; }
  else
   report "Paquete $count de $total · $name: descargando"
   source="$stage/$archive"
   /usr/bin/curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --retry 2 --retry-delay 2 --connect-timeout 15 --output "$source" "$url/$archive"
  fi
  report "Paquete $count de $total · $name: verificando SHA-256"
  [[ "$(hash_of "$source")" == "$hash" ]] || { print -u2 "Integridad incorrecta: $archive"; exit 1; }
  mkdir -- "$stage/unpacked"
  report "Paquete $count de $total · $name: instalando"
  if [[ "$kind" == zip ]]; then /usr/bin/unzip -q "$source" -d "$stage/unpacked"; else /usr/bin/tar -xzf "$source" -C "$stage/unpacked"; fi
  for marker in "${required[@]}"; do
   if ! sentinel_ok "$name" "$marker" "$stage/unpacked/$name/$marker"; then
    print -u2 "Dependencia ausente o alterada en $name: $marker. Comprueba el paquete y vuelve a instalar."; exit 1
   fi
  done
  print -r -- "$hash" > "$stage/unpacked/$name/.stemmidi-package-sha256"
  # Nunca borrar una instalación existente: conservarla si se repara.
  backup=""
  if [[ -e "$target" || -L "$target" ]]; then
   backup="$target.recuperacion.$(/bin/date +%Y%m%d-%H%M%S).$$"
   /bin/mv -- "$target" "$backup"
  fi
  if ! /bin/mv -- "$stage/unpacked/$name" "$target"; then
   [[ -z "$backup" ]] || /bin/mv -- "$backup" "$target"
   exit 1
  fi
 )
}
set +e
total=5
selected=0
if [[ -n "${STEMMIDI_PENDING_PACKAGES:-}" ]]; then
 pending_list=(${(s:,:)STEMMIDI_PENDING_PACKAGES})
 total=${#pending_list}
fi
run_install(){
 # The launcher checked every package before prompting. Recheck and repair
 # only the explicitly pending ones; avoid reverting approved user models.
 if [[ -n "${STEMMIDI_PENDING_PACKAGES:-}" && ",$STEMMIDI_PENDING_PACKAGES," != *",$2,"* ]]; then return 0; fi
 selected=$((selected+1))
 install_one "$1" "$2" "$3" "$4" "$selected" "${@:6}"
 local rc=$?
 (( rc == 0 )) || exit "$rc"
}
run_install zip music_engine 8d8e0e40992c77b2dd10eb4464ea8c7ab3f76f1b83db1dcee8345763fc2ef2b6 "$workspace/models/music_engine" 1
run_install zip neural_music 35c48d068c7a2120076523684bc894b9e8a0aa2975448c528a3b76f19b24bcb6 "$workspace/models/neural_music" 2
run_install tar director 798d140a3491f5e81137406eff86010672d1ac884fa150a19ef6fa6c7c5ddc8e "$engines/director" 3
run_install tar director_runtime fce8f7095ea1ddb79bd188e2cabe6e2b0bc836d76eee0ab864f32508b231ef1f "$engines/director_runtime" 4
run_install tar audio 84491b4be775974086146fa17065e361bc91fba351bb691920009dc5442c33d8 "$engines/audio" 5
report 'Instalación verificada' || exit 1
exit 0
