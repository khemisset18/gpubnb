#!/bin/sh
# A terminal one can read, in the folder that the renter takes home.
cd "$HOME/Enregistrer" || cd
exec xterm -title Terminal -fa "DejaVu Sans Mono" -fs 12 -bg "#101820" -fg "#f2f5f7" -sb -sl 5000 -e bash
