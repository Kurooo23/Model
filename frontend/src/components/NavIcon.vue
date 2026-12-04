<script setup>
defineProps({
  name: {
    type: String,
    required: true,
  },
  size: {
    type: Number,
    default: 20,
  },
})
</script>

<template>
  <!-- Logo merek: reticle deteksi RT-DETR membingkai siluet cabai -->
  <svg
    v-if="name === 'brand'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M4 8V5.5C4 4.67 4.67 4 5.5 4H8M16 4h2.5C19.33 4 20 4.67 20 5.5V8M20 16v2.5c0 .83-.67 1.5-1.5 1.5H16M8 20H5.5C4.67 20 4 19.33 4 18.5V16"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linecap="round"
    />
    <path
      d="M12.5 7.5c.8-1 2.1-1.3 3.1-.7-.5 1.2-.2 2.4.3 3.5.7 1.7.4 4.1-1.2 5.7-1.4 1.4-3.7 1.8-5.4 1-.6-.3-.8-.9-.4-1.4 1-.9 1.7-2.2 1.8-3.8.1-1.7.7-3.2 1.8-4.3Z"
      fill="#C0262D"
    />
    <path
      d="M12.7 7.6c-.4-.9-1.1-1.4-2-1.6"
      stroke="#1E5631"
      stroke-width="1.8"
      stroke-linecap="round"
    />
  </svg>

  <svg
    v-else-if="name === 'home'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M3.5 10.5 12 4l8.5 6.5v8.5a1 1 0 0 1-1 1h-5v-5.5h-5V20h-5a1 1 0 0 1-1-1v-8.5Z"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linejoin="round"
    />
  </svg>

  <svg
    v-else-if="name === 'cctv'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <rect
      x="3"
      y="6"
      width="13"
      height="12"
      rx="2"
      stroke="currentColor"
      stroke-width="1.8"
    />
    <path
      d="m16 10.5 5-2.8v8.6l-5-2.8v-3Z"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linejoin="round"
    />
  </svg>

  <svg
    v-else-if="name === 'analysis'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M4 19.5h16M6.5 16V11M12 16V7M17.5 16v-4"
      stroke="currentColor"
      stroke-width="1.9"
      stroke-linecap="round"
    />
  </svg>

  <svg
    v-else-if="name === 'about'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8" />
    <path
      d="M12 11.2v4.8M12 8.2h.01"
      stroke="currentColor"
      stroke-width="2"
      stroke-linecap="round"
    />
  </svg>

  <svg
    v-else-if="name === 'menu'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M4 7h16M4 12h16M4 17h16"
      stroke="currentColor"
      stroke-width="1.9"
      stroke-linecap="round"
    />
  </svg>

  <svg
    v-else-if="name === 'close'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M6 6l12 12M18 6 6 18"
      stroke="currentColor"
      stroke-width="1.9"
      stroke-linecap="round"
    />
  </svg>

  <svg
    v-else-if="name === 'collapse'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M14.5 6.5 9 12l5.5 5.5M5 5v14"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>

  <svg
    v-else-if="name === 'expand'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M9.5 6.5 15 12l-5.5 5.5M19 5v14"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>

  <svg
    v-else-if="name === 'refresh'"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
  >
    <path
      d="M19 12a7 7 0 1 1-2.05-4.95L19 9M19 4v5h-5"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>
</template>

