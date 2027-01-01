Title: Qu'est-ce que la stéganographie ? Définition
Description: La stéganographie cache un message dans un fichier ordinaire pour que personne ne le cherche. Définition, différence avec la cryptographie, histoire, techniques, exemple et détection.
NavTitle: Qu'est-ce que la stéganographie ?
Order: 5

# Qu'est-ce que la stéganographie ?

La stéganographie consiste à cacher un message dans quelque chose d'ordinaire :
une photo, une chanson, un texte, du trafic réseau. Le but n'est pas de rendre le
message illisible. Le but est que personne ne soupçonne son existence. Le
glossaire du NIST la définit comme l'art, la science et la pratique de communiquer
en cachant l'existence même de la communication [[1]](#sources).

Trois mots reviennent souvent :

- Le **support** est le fichier ordinaire qui transporte les données.
- La **charge utile** (*payload*) est la donnée cachée.
- La **stéganalyse** consiste à retrouver la charge utile, ou au moins à montrer
  qu'il y en a une.

## Stéganographie ou cryptographie ?

La cryptographie protège le contenu d'un message. La stéganographie cache le
message lui-même. Un fichier chiffré est facile à repérer et difficile à lire. Un
fichier caché est facile à lire dès qu'on sait où il est.

| | Cryptographie | Stéganographie |
|---|---|---|
| Ce qui est caché | Le sens | L'existence |
| Ce que voit un observateur | Des données illisibles | Un fichier ordinaire |
| Elle échoue quand | La clé ou l'algorithme est cassé | Quelqu'un trouve la charge utile |

On combine souvent les deux : la charge utile est d'abord chiffrée, puis cachée.
C'est ce que fait [steghide](/fr/wiki/tools/steghide) par défaut.

Le modèle classique est le problème des prisonniers, décrit par Gustavus Simmons :
deux prisonniers préparent une évasion alors qu'un gardien lit toutes leurs
lettres. Une lettre codée serait bloquée, il faut donc que le plan passe pour une
lettre anodine [[2]](#sources).

## Exemples historiques

- **Sous les cheveux.** Hérodote raconte qu'Histiée a rasé la tête d'un esclave,
  marqué un message sur son crâne et attendu que les cheveux repoussent avant de
  l'envoyer à Milet [[3]](#sources).
- **Sous la cire.** Dans le même ouvrage, Démarate prévient Sparte de l'invasion
  perse. Il retire la cire d'une tablette, écrit sur le bois, puis remet de la
  cire par-dessus [[4]](#sources).
- **Le mot lui-même.** Il vient du titre de *Steganographia*, écrit par Jean
  Trithème vers 1499 et imprimé en 1606. Le livre ressemble à un traité de magie
  et cache un traité d'écriture secrète [[5]](#sources).

## Techniques

### Images

Une image offre beaucoup de place pour des données que l'œil ignore. Dans un PNG
ou un BMP, l'astuce habituelle est de remplacer le bit de poids faible (LSB) de
chaque valeur de couleur. Dans un JPEG, les données vont dans les coefficients DCT
conservés par la compression. Les métadonnées, les palettes de couleurs et les
octets ajoutés après la fin du fichier fonctionnent aussi. Voir
[la stéganographie dans les images](/fr/wiki/techniques/images).

### Audio

La même astuce du LSB fonctionne sur les échantillons d'un fichier WAV. On peut
aussi dessiner un message dans le spectrogramme : à l'oreille c'est du bruit, et
le message se lit à l'écran. Voir
[la stéganographie audio](/fr/wiki/techniques/audio).

### Texte

Des caractères de largeur nulle, des espaces en fin de ligne ou des lettres d'un
autre alphabet qui se ressemblent peuvent porter des bits dans un texte qui se lit
normalement. Voir [texte et Unicode](/fr/wiki/techniques/text).

### Réseau

Certains champs de protocole acceptent n'importe quelle valeur, ils peuvent donc
contenir un message. En 1997, Craig Rowland a montré comment envoyer du texte dans
le champ d'identification IP et dans les numéros de séquence TCP
[[6]](#sources). Les requêtes DNS et le délai entre les paquets servent de la même
façon. Voir la [cheatsheet réseau](/fr/wiki/cheatsheet/network#covert).

## Exemple : deux messages dans une image

Nous avons créé cette image pour cette page. Elle contient deux messages cachés.

![Paysage de nuit, une lune au-dessus de montagnes. Rien ne semble inhabituel.](/static/img/wiki/steganography-example.png){: width="480" height="300" }

Pour les cacher, nous avons modifié seulement le dernier bit de certaines valeurs
de rouge et de bleu. Chaque valeur change de 1 au maximum, sur une échelle de 0 à
255. C'est invisible à l'œil.

Aperi'Solve trouve les deux. [zsteg](/fr/wiki/tools/zsteg) lit le premier dans le
canal rouge (« Bravo. Regarde maintenant le plan de bits bleu. ») :

```
b1,r,lsb,xy         .. text: "Well done. Now look at the blue bit plane."
```

Le second est un dessin, une recherche de texte ne peut donc pas le trouver. Le
[décomposeur de plans de bits](/fr/wiki/tools/decomposer) le montre dans le bit de
poids faible du canal bleu :

![Les mots HIDDEN IN PLAIN SIGHT en blanc sur un bruit noir et blanc.](/static/img/wiki/steganography-example-blue-bit-0.png){: width="480" height="300" }

Le bruit autour des lettres est normal : c'est le bit de poids faible de l'image
d'origine. Pour essayer vous-même, enregistrez la première image et envoyez-la
depuis la [page d'accueil](/fr/).

## Comment la détecter

1. **Vérifier le fichier.** Comparer l'extension et le type réel, chercher des
   données après la fin du fichier, lire les métadonnées.
2. **Le regarder.** Afficher chaque plan de bits d'une image et le spectrogramme
   d'un son.
3. **Essayer les outils connus.** zsteg, steghide, jsteg et d'autres reconnaissent
   chacun leur propre format.
4. **Utiliser les statistiques.** Modifier les LSB laisse des traces qu'un test du
   khi-deux ou une analyse RS peut mesurer. Voir
   [la stéganalyse](/fr/wiki/techniques/steganalysis).

Aucun outil ne peut prouver qu'un fichier est sain. Une charge utile courte,
chiffrée et répartie dans une grande image ne laisse presque rien à mesurer. Si
vous avez le fichier d'origine, comparez les deux : c'est le plus simple.

## Dans les CTF

La stéganographie est une catégorie courante en CTF. La charge utile est faite
pour être trouvée, les astuces sont donc souvent simples : un texte dans les
métadonnées, un ZIP après la fin d'une image, un message dans les LSB, un mot de
passe steghide caché ailleurs dans le challenge. Suivez la
[méthodologie](/fr/wiki/methodology) et gardez la [cheatsheet](/fr/cheatsheet)
ouverte.

## Dans les malwares

Des attaquants s'en servent pour faire passer du code ou des commandes à travers
des filtres qui ne voient qu'une image. MITRE ATT&CK suit cette technique sous
l'identifiant T1027.003 et liste les groupes et les malwares qui l'utilisent
[[7]](#sources). Un exemple est PNGLoad, décrit par ESET en 2022. Il lit les bits
de poids faible des pixels d'un PNG, puis déchiffre et exécute ce qu'il trouve
[[8]](#sources).

Ouvrir une telle image ne vous infecte pas. Il faut qu'un programme déjà présent
sur la machine extraie la charge utile et l'exécute.

## Sources

1. NIST, [Glossary: steganography](https://csrc.nist.gov/glossary/term/steganography)
2. G. J. Simmons, [The Prisoners' Problem and the Subliminal Channel](https://link.springer.com/chapter/10.1007/978-1-4684-4730-9_5), 1984
3. Hérodote, [Histoires, 5.35](https://www.perseus.tufts.edu/hopper/text?doc=Hdt.+5.35) (en anglais)
4. Hérodote, [Histoires, 7.239](https://www.perseus.tufts.edu/hopper/text?doc=Hdt.+7.239) (en anglais)
5. Wikipédia, [Steganographia](https://en.wikipedia.org/wiki/Steganographia) (en anglais)
6. C. H. Rowland, [Covert Channels in the TCP/IP Protocol Suite](https://firstmonday.org/ojs/index.php/fm/article/view/528), First Monday, 1997
7. MITRE ATT&CK, [T1027.003: Steganography](https://attack.mitre.org/techniques/T1027/003/)
8. ESET, [Worok: The big picture](https://www.eset.com/blog/en/research/worok-big-picture/), 2022
