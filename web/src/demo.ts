/** Stands in for the server in the online demo, with answers saved by scripts/record_demo.py. */
import answers from "../demo/answers.json";

export async function answerFromRecording<T>(path: string, method: string): Promise<T> {
  const saved = (answers as { [request: string]: unknown })[method === "GET" ? path : `${method} ${path}`];
  if (saved !== undefined) return saved as T;
  if (method === "GET") throw new Error("This online demo does not include it.");
  throw new Error("This online demo only shows saved recordings. Install the recorder to do this on your own computer.");
}
