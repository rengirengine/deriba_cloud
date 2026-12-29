/** Text that /privacy/ and /app-store/privacy/ share. */
export function Measurements() {
  return (
    <>
      <p>
        Deriba stores the measurements on your Mac and does not require an account. It deletes the results of individual pings after about 7
        days, the statistics per minute after at most 90 days and the statistics per hour after 5 years.
      </p>
      <p>
        To measure the connection, Deriba contacts your router, servers of Cloudflare, Google and Quad9, and websites of Apple. The
        operators of these servers receive the public IP address of your network, to which they send the responses.
      </p>
    </>
  );
}

export function StorageByProviders() {
  return (
    <p>
      Anthropic and OpenAI store the questions and answers for up to 30 days. Neither company uses them to train its models unless the owner
      of the API account permits it. For details, read{" "}
      <a href="https://platform.claude.com/docs/en/manage-claude/api-and-data-retention">how Anthropic stores data</a> and{" "}
      <a href="https://developers.openai.com/api/docs/guides/your-data">how OpenAI stores data</a>.
    </p>
  );
}
