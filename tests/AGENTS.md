# Test Rules

- Use integration tests through the nfclient public client interface.
- IMPORTANT: avoid unit tests and mocking
- Look for an existing test that covers the same behavior. Extend it when the additional case fits naturally and keeps the test easy to follow.
- Keep each test small and focused on one behavior. If a change needs different setup or verifies a separate behavior, add a focused test method.
- IMPORTANT: Write every test as a method on a test class. 
- ALWAYS add tests for an existing task to that task's existing class. 
- Create a new test class only when introducing tests for a completely new task or feature.
