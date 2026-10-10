import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, mockApi, problem, renderAt, signedOut } from "../../test/api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const options = (passwordReset: boolean) => () =>
  json(200, {
    email_code_enabled: false,
    email_code_domains: [],
    password_reset_enabled: passwordReset,
  });

describe("self-service password reset (RM-104)", () => {
  it("offers Forgot password? only when reset links can be emailed", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": options(true),
    });
    renderAt("/sign-in");

    expect(
      await screen.findByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password");
    cleanup();

    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": options(false),
    });
    renderAt("/sign-in");
    expect(
      await screen.findByText(/Your ResearchMAP administrator can reset it/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Forgot password?" })).toBeNull();
  });

  it("asks for a link and answers the same whatever the address", async () => {
    const calls = mockApi({
      "GET /api/v1/me": signedOut,
      "POST /api/v1/auth/password-reset-requests": () =>
        json(202, { status: "accepted" }),
    });
    renderAt("/forgot-password");

    fireEvent.click(
      await screen.findByRole("button", { name: "Email me a reset link" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Enter your email address.",
    );
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "rui@researchmap.test" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Email me a reset link" }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "If rui@researchmap.test has a ResearchMAP account that signs in with a password, we've emailed it a link",
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      email: "rui@researchmap.test",
    });
  });

  it("sets a new password from the link's token and keeps the token out of the address", async () => {
    window.history.replaceState(null, "", "/reset-password#token=abc123token");
    const calls = mockApi({
      "GET /api/v1/me": signedOut,
      "POST /api/v1/auth/password-resets": () =>
        new Response(null, { status: 204 }),
    });
    renderAt("/reset-password");

    const next = await screen.findByLabelText("New password");
    expect(window.location.hash).toBe("");
    fireEvent.change(next, { target: { value: "a much better passphrase" } });
    fireEvent.change(screen.getByLabelText("Confirm new password"), {
      target: { value: "a different passphrase" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The passwords do not match.",
    );
    fireEvent.change(screen.getByLabelText("Confirm new password"), {
      target: { value: "a much better passphrase" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "You've been signed out everywhere",
    );
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      token: "abc123token",
      new_password: "a much better passphrase",
    });
  });

  it("explains an invalid or expired link and offers a new one", async () => {
    window.history.replaceState(null, "", "/reset-password#token=used-token");
    mockApi({
      "GET /api/v1/me": signedOut,
      "POST /api/v1/auth/password-resets": () =>
        problem(
          400,
          "reset_link_invalid",
          "This link is invalid or has expired. Ask for a new one.",
        ),
    });
    renderAt("/reset-password");

    fireEvent.change(await screen.findByLabelText("New password"), {
      target: { value: "a much better passphrase" },
    });
    fireEvent.change(screen.getByLabelText("Confirm new password"), {
      target: { value: "a much better passphrase" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This link is invalid or has expired",
      ),
    );
    expect(
      screen.getByRole("link", { name: "Ask for a new link" }),
    ).toHaveAttribute("href", "/forgot-password");
  });

  it("treats a page opened without a token as an invalid link", async () => {
    mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/reset-password");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This link is invalid or has expired",
    );
    expect(screen.queryByLabelText("New password")).toBeNull();
  });
});
