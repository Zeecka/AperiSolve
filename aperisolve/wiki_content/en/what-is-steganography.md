Title: What Is Steganography? Definition and Examples
Description: Steganography hides a message inside an ordinary file so that nobody looks for it. Definition, difference with cryptography, history, techniques, a worked example and detection.
NavTitle: What is steganography?
Order: 5

# What is steganography?

Steganography is the practice of hiding a message inside something ordinary: a
photo, a song, a text, network traffic. The goal is not to make the message
unreadable. The goal is that nobody suspects there is a message. The NIST
glossary defines it as "the art, science, and practice of communicating in a way
that hides the existence of the communication" [[1]](#sources).

Three words come back often:

- The **cover** is the ordinary file that carries the data.
- The **payload** is the hidden data.
- **Steganalysis** is the work of finding the payload, or at least of showing
  that there is one.

## Steganography or cryptography?

Cryptography protects the content of a message. Steganography hides the message
itself. An encrypted file is easy to spot and hard to read. A hidden file is easy
to read once you know where it is.

| | Cryptography | Steganography |
|---|---|---|
| What is hidden | The meaning | The existence |
| What an observer sees | Unreadable data | An ordinary file |
| It fails when | The key or the algorithm is broken | Someone finds the payload |

Both are often used together: the payload is encrypted first, then hidden.
[steghide](/wiki/tools/steghide) does this by default.

The classic model is the prisoners' problem, described by Gustavus Simmons: two
prisoners plan an escape through a warden who reads all their letters. A coded
letter would be stopped, so the plan has to pass as an innocent one
[[2]](#sources).

## Historical examples

- **Under the hair.** Herodotus tells how Histiaeus shaved the head of a slave,
  marked a message on his scalp and waited for the hair to grow back before
  sending him to Miletus [[3]](#sources).
- **Under the wax.** In the same work, Demaratus warns Sparta of the Persian
  invasion. He scrapes the wax off a writing tablet, writes on the wood, and
  covers it with wax again [[4]](#sources).
- **The word itself.** It comes from the title of *Steganographia*, written by
  Johannes Trithemius around 1499 and printed in 1606. The book looks like a
  treatise on magic and hides a treatise on secret writing [[5]](#sources).

## Techniques

### Images

An image has a lot of room for data that the eye ignores. In a PNG or a BMP, the
usual trick is to replace the least significant bit (LSB) of each color value. In
a JPEG, the data goes into the DCT coefficients that the compression keeps.
Metadata, color palettes and bytes added after the end of the file work too. See
[image steganography](/wiki/techniques/images).

### Audio

The same LSB trick works on WAV samples. A message can also be drawn in the
spectrogram: it sounds like noise, and you read it on the screen. See
[audio steganography](/wiki/techniques/audio).

### Text

Zero-width characters, spaces at the end of lines, or letters from another
alphabet that look the same can carry bits in a text that reads normally. See
[text and Unicode steganography](/wiki/techniques/text).

### Network

Some protocol fields can hold any value, so they can hold a message. In 1997,
Craig Rowland showed how to send text in the IP identification field and in TCP
sequence numbers [[6]](#sources). DNS queries and the delay between packets are
used the same way. See the [network cheatsheet](/wiki/cheatsheet/network#covert).

## Example: two messages in one picture

We made this picture for this page. It contains two hidden messages.

![Night landscape with a moon above mountains. Nothing looks unusual.](/static/img/wiki/steganography-example.png){: width="480" height="300" }

To hide them, we changed only the last bit of some red and blue values. Each
value moves by 1 at most, on a scale from 0 to 255. You cannot see it.

Aperi'Solve finds both. [zsteg](/wiki/tools/zsteg) reads the first one in the red
channel:

```
b1,r,lsb,xy         .. text: "Well done. Now look at the blue bit plane."
```

The second one is a drawing, so a text search cannot find it. The
[bit-plane decomposer](/wiki/tools/decomposer) shows it in the lowest bit of the
blue channel:

![The words HIDDEN IN PLAIN SIGHT in white on black and white noise.](/static/img/wiki/steganography-example-blue-bit-0.png){: width="480" height="300" }

The noise around the letters is normal: it is the lowest bit of the original
picture. To try it yourself, save the first picture and upload it on the
[home page](/).

## How it is detected

1. **Check the file.** Compare the extension with the real type, look for data
   after the end of the file, read the metadata.
2. **Look at it.** View each bit plane of an image and the spectrogram of a
   sound.
3. **Try the known tools.** zsteg, steghide, jsteg and others each recognize their
   own format.
4. **Use statistics.** Changing the LSBs leaves marks that a chi-square test or an
   RS analysis can measure. See [steganalysis](/wiki/techniques/steganalysis).

No tool can prove that a file is clean. A short, encrypted payload spread over a
large picture leaves almost nothing to measure. If you have the original file,
compare the two: that is the easiest way.

## In CTF challenges

Steganography is a common CTF category. The payload is meant to be found, so the
tricks are often simple: text in the metadata, a ZIP after the end of an image, a
message in the LSBs, a steghide password hidden elsewhere in the challenge. Follow
the [methodology](/wiki/methodology) and keep the [cheatsheet](/cheatsheet) open.

## In malware

Attackers use it to get code or commands past filters that only see a picture.
MITRE ATT&CK tracks the technique as T1027.003 and lists the groups and malware
that use it [[7]](#sources). One example is PNGLoad, described by ESET in 2022. It
reads the least significant bits of the pixels of a PNG, then decrypts and runs
what it finds [[8]](#sources).

Opening such a picture does not infect you. A program already on the machine has
to extract the payload and run it.

## Sources

1. NIST, [Glossary: steganography](https://csrc.nist.gov/glossary/term/steganography)
2. G. J. Simmons, [The Prisoners' Problem and the Subliminal Channel](https://link.springer.com/chapter/10.1007/978-1-4684-4730-9_5), 1984
3. Herodotus, [Histories, 5.35](https://www.perseus.tufts.edu/hopper/text?doc=Hdt.+5.35)
4. Herodotus, [Histories, 7.239](https://www.perseus.tufts.edu/hopper/text?doc=Hdt.+7.239)
5. Wikipedia, [Steganographia](https://en.wikipedia.org/wiki/Steganographia)
6. C. H. Rowland, [Covert Channels in the TCP/IP Protocol Suite](https://firstmonday.org/ojs/index.php/fm/article/view/528), First Monday, 1997
7. MITRE ATT&CK, [T1027.003: Steganography](https://attack.mitre.org/techniques/T1027/003/)
8. ESET, [Worok: The big picture](https://www.eset.com/blog/en/research/worok-big-picture/), 2022
