HotspotCast
===========

Diffuse en direct le son de votre Mac sur un HomePod, une paire stéréo de HomePod ou une autre enceinte AirPlay. Utile lorsque la fonction AirPlay de macOS échoue, par exemple parce que les enceintes sont connectées via le partage Internet du Mac.

Nécessite macOS 14.4 ou une version ultérieure. « AppleSilicon » est destiné aux Mac équipés d’une puce M, « Intel » aux Mac plus anciens (voir menu Pomme > À propos de ce Mac).


INSTALLATION

1. Faites glisser HotspotCast dans le dossier Applications, puis ouvrez-le.
2. macOS indique qu’il ne peut pas vérifier l’app, car elle n’est pas notariée par Apple. Ne l’ouvrez que si vous faites confiance à sa source : Réglages Système > Confidentialité et sécurité > tout en bas « Ouvrir quand même ».
3. Une icône d’enceinte apparaît en haut à droite dans la barre des menus.


UTILISATION

1. Cliquez sur l’icône et activez l’interrupteur. macOS demande l’accès au réseau local et à l’enregistrement des sons du système. Autorisez les deux. Rien n’est enregistré.
2. Si vous avez plusieurs enceintes, choisissez-en une sous « Sortie ».
3. Laissez les haut-parleurs du Mac sélectionnés comme sortie audio. Le son du Mac est coupé pendant la diffusion.


BON À SAVOIR

- Le son est retardé d’environ une seconde : bien pour la musique, inadapté aux vidéos.
- Coupures ou grésillements : Délai > « Stable ». Le son est alors retardé d’un peu moins de 2 secondes.
- Les touches de volume du Mac règlent les enceintes pendant la diffusion. Ensuite, le Mac retrouve son propre volume.
- « Exclure des apps » : les apps et les sons du système cochés sont lus sur le Mac au lieu des enceintes.
- Après 5 minutes de silence, HotspotCast libère les enceintes. La diffusion reprend dès qu’un son dure plus d’une seconde.
- Une fois par jour, HotspotCast demande à GitHub s’il existe une version plus récente et l’affiche dans le menu. Rien n’est installé automatiquement. « Rechercher les nouvelles versions » permet de désactiver cette fonction.
- La gauche et la droite sont inversées : Sortie > « Inverser gauche et droite ».
- Les appareils qui exigent un jumelage ou un mot de passe ne sont pas affichés.
- Testé avec une paire stéréo de HomePod 2 et un iMac M1. La version Intel a été créée, mais pas encore testée.
- Journal en cas de problème : « Afficher le journal » dans le menu (~/Library/Logs/HotspotCast/hotspotcast.log)
- Code source, nouvelles versions et signalement d’erreurs : https://github.com/j-boettcher/hotspot-cast

HotspotCast est un logiciel libre sous licence MIT (voir LICENSE). Il contient Python, pyatv et d’autres bibliothèques libres. Leurs licences se trouvent dans l’app sous Contents/Resources/python/lib/python3.12.
