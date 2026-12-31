/**
 * A log of the public repository can be read by everybody. This locks a folder so that only one person can open it again.
 *   node seal.mjs <public.pem> <folder>                    prints it, line by line
 *   node seal.mjs open <private.pem> <log> <folder>        finds those lines in a log and unpacks them
 */
import { execFileSync } from "node:child_process";
import { constants, createCipheriv, createDecipheriv, privateDecrypt, publicEncrypt, randomBytes } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";

const [first, ...rest] = process.argv.slice(2),
  rsa = (key) => ({ key, padding: constants.RSA_PKCS1_OAEP_PADDING, oaepHash: "sha256" }),
  big = { maxBuffer: 500_000_000 };
if (first !== "open") {
  const key = randomBytes(32), iv = randomBytes(12), lock = createCipheriv("aes-256-gcm", key, iv);
  const data = Buffer.concat([lock.update(execFileSync("tar", ["-cz", "-C", rest[0], "."], big)), lock.final()]);
  console.log(`sealed key ${[publicEncrypt(rsa(readFileSync(first)), key), iv, lock.getAuthTag()].map((part) => part.toString("base64")).join(" ")}`);
  for (const line of data.toString("base64").match(/.{1,60000}/g)) console.log(`sealed ${line}`);
} else {
  const [secret, log, folder] = rest, lines = [...readFileSync(log, "utf8").matchAll(/sealed (key )?([A-Za-z0-9+/= ]+)/g)];
  const [key, iv, tag] = lines.find(([, head]) => head)[2].split(" ").map((part) => Buffer.from(part, "base64"));
  const open = createDecipheriv("aes-256-gcm", privateDecrypt(rsa(readFileSync(secret)), key), iv).setAuthTag(tag);
  mkdirSync(folder, { recursive: true });
  const data = Buffer.from(lines.filter(([, head]) => !head).map(([, , part]) => part).join(""), "base64");
  execFileSync("tar", ["-xz", "-C", folder], { ...big, input: Buffer.concat([open.update(data), open.final()]) });
}
