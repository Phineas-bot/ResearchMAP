import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { type FormField, formLevelError, summaryItems } from "../../ui/forms";
import { Notice, ProblemNotice } from "../../ui/States";
import {
  type DepartmentChoice,
  enrollmentDepartments,
  type Me,
  requestEmailCode,
  type ResearcherType,
  signInWithEmailCode,
} from "./api";
import { emailCodeSchema, enrollmentSchema } from "./schemas";

type CodeValues = { email: string; code: string };
type EnrollmentValues = { department_id: string; researcher_type: string };

const CODE_FIELDS: readonly FormField<CodeValues>[] = [
  { name: "email", id: "code-email", label: "University email" },
  { name: "code", id: "code-value", label: "Personal code" },
];
const ENROLLMENT_FIELDS: readonly FormField<EnrollmentValues>[] = [
  { name: "department_id", id: "enroll-department", label: "Department" },
  { name: "researcher_type", id: "enroll-type", label: "I am a" },
];
const RESEARCHER_TYPES: readonly { value: ResearcherType; label: string }[] = [
  { value: "bsc_student", label: "BSc student" },
  { value: "masters_student", label: "Master's student" },
  { value: "faculty_researcher", label: "Faculty researcher" },
];

/** Sign-in with a university email and the personal code it received (RM-094). */
export function EmailCodeSignIn({
  domains,
  onSignedIn,
}: {
  domains: readonly string[];
  onSignedIn: (me: Me) => void;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [enrolling, setEnrolling] = useState<{
    email: string;
    code: string;
    departments: DepartmentChoice[];
  } | null>(null);
  const form = useForm<CodeValues>({
    shouldFocusError: false,
    resolver: zodResolver(emailCodeSchema(domains)),
    defaultValues: { email: "", code: "" },
  });

  const signIn = useMutation({
    mutationFn: (values: CodeValues) => signInWithEmailCode(values),
    onSuccess: onSignedIn,
    onError: (error, values) => {
      const departments = enrollmentDepartments(error);
      if (departments) {
        setEnrolling({ email: values.email, code: values.code, departments });
      }
    },
  });
  const sendCode = useMutation({
    mutationFn: (email: string) => requestEmailCode(email),
    onSuccess: (_, email) => setSentTo(email.trim()),
  });

  if (enrolling) {
    return (
      <EnrollmentForm
        {...enrolling}
        onSignedIn={onSignedIn}
        onBack={() => setEnrolling(null)}
      />
    );
  }

  const errors = form.formState.errors;
  const submit = form.handleSubmit(
    (values) => {
      sendCode.reset();
      signIn.mutate(values);
    },
    () => setSummaryFocus((count) => count + 1),
  );
  const emailMe = async () => {
    signIn.reset();
    if (await form.trigger("email")) {
      sendCode.mutate(form.getValues("email"));
    } else {
      setSummaryFocus((count) => count + 1);
    }
  };
  const failure = enrollmentDepartments(signIn.error) ? null : signIn.error;

  return (
    <form className="form" noValidate onSubmit={submit}>
      <ErrorSummary
        action="signing in"
        items={summaryItems(errors, CODE_FIELDS)}
        focusKey={summaryFocus}
      />
      <ProblemNotice
        error={formLevelError(failure ?? sendCode.error)}
        fallback="Sign-in failed. Try again."
      />
      {sentTo ? (
        <Notice tone="success" role="status" title="Check your email">
          <p>
            If {sentTo} can use university sign-in, we have emailed it a
            personal code. Keep that email: you use the same code every time.
            You can ask for a new one after 10 minutes.
          </p>
        </Notice>
      ) : null}
      <Field
        id="code-email"
        label="University email"
        hint={
          domains.length
            ? `Your address ending in @${domains.join(" or @")}.`
            : undefined
        }
        error={errors.email?.message}
      >
        <input
          className="input"
          type="email"
          autoComplete="username"
          {...form.register("email")}
        />
      </Field>
      <Field
        id="code-value"
        label="Personal code"
        hint="From your ResearchMAP sign-in email, for example K7QM-4XPA-9TRC."
        error={errors.code?.message}
      >
        <input
          className="input num"
          autoComplete="one-time-code"
          autoCapitalize="characters"
          spellCheck={false}
          {...form.register("code")}
        />
      </Field>
      <Button
        type="submit"
        variant="primary"
        size="lg"
        disabled={signIn.isPending}
      >
        {signIn.isPending ? "Signing in…" : "Sign in"}
      </Button>
      <p className="auth__note">
        First time here, or lost your code?{" "}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={sendCode.isPending}
          onClick={() => void emailMe()}
        >
          {sendCode.isPending ? "Sending…" : "Email me a code"}
        </Button>
      </p>
    </form>
  );
}

function EnrollmentForm({
  email,
  code,
  departments,
  onSignedIn,
  onBack,
}: {
  email: string;
  code: string;
  departments: DepartmentChoice[];
  onSignedIn: (me: Me) => void;
  onBack: () => void;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<EnrollmentValues>({
    shouldFocusError: false,
    resolver: zodResolver(enrollmentSchema),
    defaultValues: { department_id: "", researcher_type: "" },
  });
  const enroll = useMutation({
    mutationFn: (values: EnrollmentValues) =>
      signInWithEmailCode({
        email,
        code,
        department_id: values.department_id,
        researcher_type: values.researcher_type as ResearcherType,
      }),
    onSuccess: onSignedIn,
  });
  const errors = form.formState.errors;
  const faculties = [...new Set(departments.map((item) => item.faculty_name))];
  const submit = form.handleSubmit(
    (values) => enroll.mutate(values),
    () => setSummaryFocus((count) => count + 1),
  );

  return (
    <form className="form" noValidate onSubmit={submit}>
      <div className="auth__intro">
        <h2 className="auth__subtitle">Welcome to ResearchMAP</h2>
        <p className="auth__lede">
          Your code is correct. Choose your department and what best describes
          you to finish creating your account for {email}.
        </p>
      </div>
      <ErrorSummary
        action="creating your account"
        items={summaryItems(errors, ENROLLMENT_FIELDS)}
        focusKey={summaryFocus}
      />
      <ProblemNotice
        error={formLevelError(
          enrollmentDepartments(enroll.error) ? null : enroll.error,
        )}
        fallback="Your account could not be created. Try again."
      />
      <Field
        id="enroll-department"
        label="Department"
        error={errors.department_id?.message}
      >
        <SelectInput {...form.register("department_id")}>
          <option value="">Choose your department</option>
          {faculties.map((faculty) => (
            <optgroup key={faculty} label={faculty}>
              {departments
                .filter((item) => item.faculty_name === faculty)
                .map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
            </optgroup>
          ))}
        </SelectInput>
      </Field>
      <Field
        id="enroll-type"
        label="I am a"
        error={errors.researcher_type?.message}
      >
        <SelectInput {...form.register("researcher_type")}>
          <option value="">Choose one</option>
          {RESEARCHER_TYPES.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Button
        type="submit"
        variant="primary"
        size="lg"
        disabled={enroll.isPending}
      >
        {enroll.isPending ? "Creating your account…" : "Create my account"}
      </Button>
      <p className="auth__note">
        An administrator can correct these later.{" "}
        <Button type="button" variant="ghost" size="sm" onClick={onBack}>
          Back
        </Button>
      </p>
    </form>
  );
}
