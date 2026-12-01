<script setup lang="ts">
import BrandMark from './BrandMark.vue'
import SiliconStack from './SiliconStack.vue'
</script>
<template>
  <div class="auth-page">
    <header class="masthead"><div class="brand-stack"><div class="wordmark"><BrandMark/> ICOSP</div><span>账户中心</span></div></header>
    <main class="auth-layout">
      <aside class="identity-panel" aria-label="智算运营调度系统">
        <div class="identity-content"><p class="product-title">智算运营<span>调度系统</span></p>
          <p class="english-title" lang="en">Intelligent Computing Operations<br>&amp; Scheduling Platform</p></div>
        <SiliconStack/>
      </aside>
      <section class="auth-surface glass"><div class="auth-inner"><slot/></div></section>
    </main>
  </div>
</template>
