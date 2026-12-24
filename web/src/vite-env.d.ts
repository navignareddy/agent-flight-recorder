/// <reference types="vite/client" />

// Typed by hand, because working out the type of a large recording slows the type check down.
declare module "*/answers.json" {
  const answers: unknown;
  export default answers;
}
